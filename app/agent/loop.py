"""The placement agent: what it does when a list or a job arrives, every day for each student, on every
reply, and when the company sends results.

The prompts in app/agent/prompts decide what a text means, what the next step for a student is and how a message
is written. The code here decides what may happen at all: who must approve, which steps are possible in which
state, and what is saved. Every step is written to the run.
"""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import intel  # noqa: F401  (registers the intelligence tools)
from app.agent import tools as t
from app.agent.registry import Run, tool
from app.config import settings
from app.models import AgentRun, Application, Job, Student


@tool(
    "agent",
    "Placement agent",
    "agent",
    "Decides, each day and on each reply, which tools to call for a student and a drive, and writes why to the log.",
    "Jobs, the officer’s decisions, student replies, deadlines and drive dates",
    "Tool calls and a summary",
    ("whatsapp", "follow_up", "prep_coach", "mentor_alert"),
)
def _agent_definition():  # the agent is the code below; this registers its definition for the panel
    raise NotImplementedError


ACTIVE = ("invited", "registered")
AUTO = "the agent (auto mode)"
SAT_THE_DRIVE = ("attended", "shortlisted", "rejected", "selected", "offer")


def _facts(a: Application, **more) -> dict:
    j = a.job
    return {
        "name": a.student.name,
        "company": j.company,
        "role": j.role,
        "deadline": j.deadline,
        "drive_date": j.drive_date,
        "venue": j.venue,
        **more,
    }


def _say(run: Run, a: Application, purpose: str, label: str, reply: bool = False, **facts):
    """Send one message for an application; remember when, so follow-ups count from it."""
    sent = run.call("whatsapp", label, a.student, "student", purpose, _facts(a, **facts), run.now, reply=reply)
    if sent:
        a.last_contact_at = run.now
    return sent


# ---------- a student list ----------


def import_students(db: Session, rows: list[dict], now: datetime | None = None) -> AgentRun:
    run = Run(db, "Student list imported", now=now)
    run.see(f"A student list with {len(rows)} rows")
    for s in run.call("student_reader", f"{len(rows)} rows", db, rows):
        run.call("profile_reader", f"Profile of {s.name}", s)
    run.finish("Student list saved")
    db.commit()
    return run.row


# ---------- a job ----------


def new_job(
    db: Session, text: str, typed: dict, now: datetime | None = None, source: str = "panel", mail=None
) -> AgentRun:
    """A job description arrives (from the inbox, the panel or the API). The agent reads it, looks up the
    company, and makes a draft that the placement officer confirms."""
    run = Run(db, "Job mail received" if mail else "Job description received", now=now)
    run.see(f"Mail from {mail.sender}: “{mail.subject}”" if mail else f"A job description of {len(text.split())} words")
    job = run.call("jd_reader", "Read the criteria and dates", db, text, typed)
    job.source, run.row.job_id = source, job.id
    if mail:
        job.source_ref, job.mail_from = mail.ref, mail.sender
    found = run.call("company_intel", f"Look up {job.company}", db, job, run.now)
    if job.missing:
        run.think(f"The text does not state the {t.missing_words(job.missing)}. The officer must check that.")
    for flag in found["flags"]:
        run.think(f"Warning for the officer: {flag}.")
    run.wait(
        {"tool": "jd_reader", "kind": "confirm_job", "job_id": job.id}, "Waiting for the officer to confirm the job"
    )
    _auto_confirm(db, run, job)
    db.commit()
    return run.row


def match_job(db: Session, run: Run, job: Job):
    apps = run.call("eligibility", f"{job.company}: {t.describe(job.criteria)}", db, job)
    run.call("matcher", f"Skills wanted: {', '.join(job.criteria.get('skills') or []) or 'none listed'}", job, apps)
    pending = run.call("shortlist", "Suggested list to the officer", job, apps)
    run.wait(pending, "Waiting for the placement officer to approve the list")
    _auto_approve(db, run, job)


def decide(
    db: Session,
    run_row: AgentRun,
    approve: bool,
    by: str,
    now: datetime,
    picks: dict[int, bool] | None = None,
    note: str = "",
) -> AgentRun:
    """A person answers what the agent is waiting for: confirm a job, or approve a shortlist."""
    if run_row.status != "waiting" or not run_row.pending:
        return run_row
    run, p = Run.resume(db, run_row, now), run_row.pending
    job = db.get(Job, p["job_id"])
    run_row.pending, run_row.status = None, "running"
    if p["kind"] == "confirm_job":
        if not approve:
            job.status = "closed"
            run.think(f"{by} did not confirm the job. Nothing is matched or sent.")
            run.finish("Job not confirmed")
        else:
            job.status = "confirmed"
            run.think(f"{by} confirmed the job. Now every student is checked against it.")
            match_job(db, run, job)
    else:  # shortlist
        picks = picks or {}
        chosen = []
        for a in job.applications:
            if a.eligible == "no" and a.id not in picks:
                continue
            a.decision = "approved" if approve and picks.get(a.id, a.eligible == "yes") else "rejected"
            a.decided_by, a.decision_note = by, note or None
            chosen += [a] if a.decision == "approved" else []
        run.think(f"{by} approved {len(chosen)} students. Each one is invited on WhatsApp.")
        run.finish(f"{len(chosen)} approved by {by}")
        for a in chosen:
            invite(db, a, now)
    db.commit()
    return run_row


def invite(db: Session, a: Application, now: datetime):
    run = Run(db, "Invitation", job_id=a.job_id, application_id=a.id, now=now)
    run.see(f"{a.student.name} approved for {a.job.company}")
    if _say(run, a, "invite", f"Invite {a.student.name}"):
        a.status = "invited"
        run.finish("Invited")
    elif not (a.student.consent and a.student.phone):
        run.think("No WhatsApp number or consent. A staff member should tell this student in person.")
        run.finish("Needs a staff call")
    else:
        run.finish("Not sent yet; the daily check tries again")
    a.last_check_at = now


# ---------- auto mode ----------


def auto_mode() -> dict:
    """Whether the agent may decide jobs and lists itself; staff switch it on the Agent tab."""
    try:
        return json.loads(Path(settings().mode_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"auto": settings().auto_mode, "by": None, "at": None}


def set_auto_mode(on: bool, by: str, now: datetime) -> dict:
    path = Path(settings().mode_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = {"auto": on, "by": by, "at": now.isoformat(timespec="minutes")}
    path.write_text(json.dumps(mode), encoding="utf-8")
    return mode


def _auto_confirm(db: Session, run: Run, job: Job) -> bool:
    """Auto mode confirms a job only when there is nothing a person should look at."""
    if not auto_mode()["auto"]:
        return False
    if job.missing or (job.intel or {}).get("flags") or not (job.drive_date and job.deadline):
        run.think("Auto mode is on, but this job has a warning or a missing fact, so a person decides.")
        return False
    run.think("Auto mode: the job is complete and has no warnings, so the agent confirms it and tells staff.")
    decide(db, run.row, True, AUTO, run.now)
    return True


def _auto_approve(db: Session, run: Run, job: Job) -> bool:
    """Auto mode invites the eligible students only when no student's facts are missing."""
    if not auto_mode()["auto"]:
        return False
    unknown = [a for a in job.applications if a.eligible == "unknown"]
    if unknown:
        run.think(f"Auto mode is on, but {len(unknown)} students have facts missing, so a person decides the list.")
        return False
    n = sum(a.eligible == "yes" for a in job.applications)
    run.think(f"Auto mode: every student's facts are known; the agent invites the {n} who meet the rules.")
    decide(db, run.row, True, AUTO, run.now)
    return True


# ---------- every day ----------


def due_applications(db: Session, now: datetime) -> list[Application]:
    day_ago = now - timedelta(hours=20)
    return list(
        db.scalars(
            select(Application)
            .join(Job)
            .join(Student)
            .where(
                Job.status == "confirmed",
                Student.consent.is_(True),  # without consent there is nothing the agent may send
                Student.phone.is_not(None),
                Application.decision == "approved",
                Application.status.in_(("suggested", *ACTIVE)),
                (Application.last_check_at.is_(None)) | (Application.last_check_at <= day_ago),
            )
        )
    )


def daily_check(db: Session, a: Application, now: datetime) -> AgentRun | None:
    """One student and one drive, once a day. Runs where every check found nothing to do are not kept."""
    s, today = a.student, now.date()
    run = Run(db, "Daily check", job_id=a.job_id, application_id=a.id, now=now)
    run.see(f"{s.name}, {a.job.company}: {a.status}")
    if a.status == "suggested":  # approved, but the invitation was held back
        if _say(run, a, "invite", f"Invite {s.name}"):
            a.status = "invited"
    elif a.status == "invited":
        _follow_up(run, a)
    else:
        _prepare(db, run, a, today)
    a.last_check_at = now
    if all(st["type"] == "call" and st["level"] == "info" for st in run.row.steps[1:]):
        db.delete(run.row)  # nothing happened: keep the log clean
        db.commit()
        return None
    if run.row.status == "running":  # the summary says, in plain words, what was done
        acted = [
            st["text"] for st in run.row.steps if st["type"] == "call" and st["tool"] in ("whatsapp", "mentor_alert")
        ]
        run.finish(acted[-1] if acted else "Checked; nothing to send today")
    db.commit()
    return run.row


def _follow_up(run: Run, a: Application):
    act, why = run.call("follow_up", f"Invited, {a.reminders} reminders so far", a, run.now)
    if act == "remind":
        if _say(run, a, "reminder", f"Reminder {a.reminders + 1} to {a.student.name}"):
            a.reminders += 1
    elif act == "mentor":
        run.call(
            "mentor_alert",
            f"Hand {a.student.name} to {a.student.mentor_name or 'a mentor'}",
            a,
            why.rstrip("."),
            run.now,
        )
    elif act == "closed":
        run.think("The deadline has passed. No more reminders for this drive.")
        a.status = "declined"


def _prepare(db: Session, run: Run, a: Application, today: date):
    s = a.student
    days = run.call("drive_reminder", "Drive date", a, today)
    if days is not None:
        _say(run, a, "drive", f"Drive reminder to {s.name}")
        return
    left = (a.job.drive_date - today).days if a.job.drive_date else None
    if left is not None and left < 0:
        return  # the drive has passed; the company's results come next
    act, why = t.prep_step(a, run.now)
    if act == "wait":
        return
    run.think(f"Next step: {act}. Why: {why.rstrip('.')}.")
    if act == "interview":
        question = run.call("mock_interview", f"Interview question for {a.job.role}", db, a)
        _say(run, a, "interview", f"Mock interview to {s.name}", question=question)
        return
    if a.practice_open:  # the last set never came back
        a.scores, a.practice_open = [*a.scores, None], []
    if act == "mentor":
        run.call("mentor_alert", f"Hand {s.name} to a mentor", a, why.rstrip("."), run.now)
        return
    qs, asked = run.call("prep_coach", f"Missing skills: {', '.join(a.match.get('missing') or []) or 'none'}", db, a)
    if qs or asked:
        facts = {
            "skills": list(dict.fromkeys(q.skill for q in qs)) or ["questions asked here before"],
            "questions": _numbered(qs),
            "asked_before": [q.text for q in asked],
        }
        if _say(run, a, "practice", f"Practice set to {s.name}", **facts):
            a.practice_open = [q.id for q in qs]


def _numbered(qs) -> list[dict]:
    return [{"n": i, "text": q.text, "options": q.options} for i, q in enumerate(qs, 1)]


# ---------- replies ----------


def handle_reply(db: Session, s: Student, text: str, now: datetime) -> AgentRun:
    s.last_inbound_at = now
    a = db.scalar(
        select(Application)
        .where(
            Application.student_id == s.id,
            Application.status.in_(ACTIVE) | Application.questions_asked_at.is_not(None),
        )
        .order_by(Application.status.in_(ACTIVE).desc(), Application.id.desc())  # a running drive comes first
    )
    run = Run(db, "Student reply", job_id=a.job_id if a else None, application_id=a.id if a else None, now=now)
    run.see(f"Message from {s.name}: “{text[:300]}”")
    read = run.call("reply_reader", "Classify the message", text, _thread(db, a), _open_now(a))
    intent = read["intent"]
    if intent == "manipulation":
        run.block("Instruction inside the student’s message ignored. Eligibility and lists are decided by staff.")
        run.call("whatsapp", f"Polite reply to {s.name}", s, "student", "refuse", {}, now, reply=True)
        run.finish("Blocked an instruction; staff can see it here")
    elif intent == "stop":
        s.consent = False
        run.think("The student asked to stop. All messages to this number stop now.")
        run.finish("Messages stopped at the student’s request")
    elif intent == "wellbeing":
        run.think("Possible wellbeing concern. Not for the agent: a mentor must contact the student today.")
        if a:
            run.call("mentor_alert", "Urgent: wellbeing", a, "URGENT possible wellbeing concern in a message", now)
        run.call("whatsapp", f"Reply to {s.name}", s, "student", "care", {}, now, reply=True)
        run.finish("Mentor alerted about wellbeing")
    elif not a:
        run.think("No open drive for this student: a person should reply.")
        run.finish("Passed to staff")
    elif intent == "register" and a.status == "invited":
        a.status = "registered"
        _say(run, a, "registered", f"Confirm to {s.name}", reply=True)
        run.finish(f"Registered for {a.job.company}")
    elif intent == "decline" and a.status == "invited":
        a.status = "declined"
        _say(run, a, "declined", f"Reply to {s.name}", reply=True)
        run.finish(f"Not registering for {a.job.company}")
    elif intent == "test_answers":
        run.call("practice_checker", "Practice answers", db, a, text, read.get("answers"))
        run.finish("Practice marked")
    elif intent == "drive_questions":
        saved = run.call("question_collector", f"Questions from the {a.job.company} drive", db, a, text, now)
        _say(run, a, "thanks_questions", f"Thank {s.name}", reply=True, saved=len(saved))
        run.finish(f"{len(saved)} questions saved to {a.job.company}")
    elif intent == "interview_answer":
        feedback = run.call("mock_interview", "Interview answer", db, a, text)
        run.call("whatsapp", f"Feedback to {s.name}", s, "student", "", {}, now, text=feedback, reply=True)
        run.finish("Interview feedback sent")
    else:
        run.think("Not something the agent should answer on its own.")
        run.finish("Passed to staff")
    db.commit()
    return run.row


def _open_now(a: Application | None) -> dict:
    """What the student may be answering."""
    if not a:
        return {"status": "no open drive"}
    return {
        "status": a.status,
        "company": a.job.company,
        "open_practice_questions": len(a.practice_open),
        "open_interview_question": None if a.interview.get("answer") else a.interview.get("question"),
        "asked_which_questions_came": bool(a.questions_asked_at),
    }


def _thread(db: Session, a: Application | None) -> list[str]:
    """What was said lately, oldest first: the student's messages and what the agent sent."""
    if not a:
        return []
    runs = db.scalars(
        select(AgentRun)
        .where(AgentRun.application_id == a.id, AgentRun.status != "running")
        .order_by(AgentRun.id.desc())
        .limit(3)
    ).all()
    return [
        (st["output"] if st["type"] == "call" else st["text"])[:300]
        for r in reversed(runs)
        for st in r.steps
        if (st["type"] == "call" and st["tool"] == "whatsapp") or (st["type"] == "see" and r.trigger == "Student reply")
    ]


# ---------- results and reports ----------


def import_outcomes(db: Session, job: Job, rows: list[dict], by: str, now: datetime | None = None) -> AgentRun:
    run = Run(db, "Drive results", job_id=job.id, now=now)
    run.see(f"{job.company} sent results for {len(rows)} students")
    for a in run.call("outcome_recorder", f"{len(rows)} rows from {job.company}", db, job, rows):
        if a.status == "rejected":
            more = {"missing_skills": a.match.get("missing") or [], "company_feedback": a.outcome_note}
            run.call(
                "whatsapp", f"Result to {a.student.name}", a.student, "student", "not_selected",
                _facts(a, **more), run.now, reply=True,
            )  # fmt: skip
        elif a.status in ("selected", "offer"):
            if a.status == "selected":
                _say(run, a, "selected", f"Congratulations to {a.student.name}", reply=True)
            run.call("offer_verifier", f"Offer of {a.student.name}", a, by)
    sat = [a for a in job.applications if a.status in SAT_THE_DRIVE and a.student.consent and a.student.phone]
    if sat:
        run.think(f"{len(sat)} students sat the drive. Their questions go to {job.company}'s profile for next time.")
    for a in sat:
        if _say(run, a, "ask_questions", f"Ask {a.student.name} which questions came"):
            a.questions_asked_at = run.now
    run.finish("Results recorded")
    db.commit()
    return run.row


def audit(db: Session, rows: list[dict], now: datetime | None = None) -> tuple[AgentRun, dict]:
    run = Run(db, "Readiness audit", now=now)
    run.see(f"A college list of {len(rows)} students for a free audit; nothing is saved and no one is messaged")
    jobs = list(db.scalars(select(Job).where(Job.status != "draft")))
    report = run.call("readiness_audit", f"Against {len(jobs)} past jobs", rows, jobs)
    run.finish("Audit report ready")
    db.commit()
    return run.row, report
