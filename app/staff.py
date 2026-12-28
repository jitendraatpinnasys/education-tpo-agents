"""The screens placement staff use, built around four questions:

Today        what needs me, which drives are running, what did the agent do today
Job mails    is this job real and did the agent read it right (check, correct, confirm)
Drives       where is each drive: its stages, who has replied, who is preparing, what comes next
Students     what happened with this student: profile, drives, every message and step

The agent's own view (live flow, tools, activity, logs) is under Agent details (app/panel.py).
"""

import re
from collections import Counter
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import demo
from app.agent import loop
from app.agent import tools as t
from app.agent.registry import TOOLS, Run
from app.config import settings
from app.db import get_db
from app.models import AgentRun, Application, Company, Job, Question, Student
from app.panel import recent_runs, templates, who
from app.security import staff

screens = APIRouter(prefix="/panel", dependencies=[Depends(staff)])

GOING = ("registered", "attended", "absent", "shortlisted", "rejected", "selected", "offer")


def show(request: Request, name: str, **ctx):
    return templates.TemplateResponse(request, f"staff/{name}.html", {"view": name, **ctx})


def _day(d: datetime | date) -> str:
    return f"{d.day} {d:%b}"


# ---------- Today ----------


def needs_you(db: Session) -> list[dict]:
    """Everything that waits for a person, the most urgent first: possible fake jobs, then jobs to check,
    then lists to approve."""
    items = []
    for r in db.scalars(select(AgentRun).where(AgentRun.status == "waiting").order_by(AgentRun.id)):
        j = r.job
        flags = (j.intel or {}).get("flags", []) if j else []
        if r.pending["kind"] == "confirm_job":
            fake = next((f for f in flags if "fee" in f), None)
            items.append(
                {
                    "tone": "danger" if fake else "todo",
                    "tag": "Possible fake job" if fake else "New job · step 1 of 2",
                    "title": f"{'Look at' if fake else 'Check'} the {j.company} job before students are matched",
                    "line": fake or f"{j.role}{_offer_bits(j)} · {_warnings(flags)}",
                    "href": f"/panel/jobs/{j.id}",
                    "button": "Look and decide" if fake else "Check the job",
                    "rank": 0 if fake else 1,
                }
            )
        else:
            apps = j.applications
            n = Counter(a.eligible for a in apps)
            items.append(
                {
                    "tone": "ready",
                    "tag": "Shortlist ready · step 2 of 2",
                    "title": f"Approve who gets invited to {j.company}",
                    "line": f"{n['yes']} eligible · {n['unknown']} with facts to check · "
                    "nobody is messaged until you approve",
                    "href": f"/panel/drives/{j.id}",
                    "button": "Review the list",
                    "rank": 2,
                }
            )
    return sorted(items, key=lambda i: i["rank"])


def _offer_bits(j: Job) -> str:
    i = j.intel or {}
    return "".join(f" · {v}" for v in (f"CTC {i['ctc']}" if i.get("ctc") else None, i.get("location")) if v)


def _warnings(flags: list[str]) -> str:
    return f"{len(flags)} warning{'s' if len(flags) != 1 else ''}: {flags[0].split(':')[0]}" if flags else "no warnings"


def drive_counts(j: Job) -> dict:
    st = Counter(a.status for a in j.applications if a.decision == "approved")
    return {
        "invited": sum(v for k, v in st.items() if k != "suggested"),
        "registered": sum(st[k] for k in GOING),
        "not_replied": st["invited"],
        "declined": st["declined"],
        "selected": st["selected"] + st["offer"],
        "verified": sum(a.offer_verified for a in j.applications),
    }


def sentence(r: AgentRun) -> str:
    """One line in plain words for what a run did."""
    calls = [s for s in r.steps if s["type"] == "call"]
    out = {s["tool"]: s["output"] for s in calls}
    if r.trigger in ("Job mail received", "Job description received") and r.job:
        flags = (r.job.intel or {}).get("flags", [])
        held = f"; held for you: {flags[0].split(':')[0].lower()}" if flags else ""
        return f"Read a job from {r.job.company}{held}"
    if r.trigger == "Student list imported":
        return out.get("student_reader", "Read the student list")
    if r.trigger == "Drive results":
        return f"Recorded the {r.job.company} results: {out.get('outcome_recorder', '')}"
    if r.trigger == "Student reply":
        return f"Read a message from {who(r)}: {r.summary}"
    if r.trigger == "Routine" and "mail_reader" in out:
        return f"Checked the inbox: {out['mail_reader']}"
    return r.summary or r.trigger


def agent_day(db: Session, now: datetime) -> list[dict]:
    start = datetime.combine(now.date(), time())
    runs = [r for r in recent_runs(db, 300) if r.started_at >= start and r.status != "running"]
    return [{"time": f"{r.started_at:%H:%M}", "text": sentence(r), "who": who(r)} for r in runs[:12]]


@screens.get("/today")
def today(request: Request, db: Session = Depends(get_db)):
    now = demo.agent_now(db)
    drives = db.scalars(select(Job).where(Job.status == "confirmed").order_by(Job.drive_date)).all()
    return show(
        request,
        "today",
        now=now,
        needs=needs_you(db),
        drives=[{"job": j, "n": drive_counts(j), "left": _left(j, now.date())} for j in drives],
        day=agent_day(db, now),
        last_mail=db.scalar(
            select(AgentRun.started_at).where(AgentRun.trigger == "Routine").order_by(AgentRun.id.desc())
        ),
    )


def _left(j: Job, today: date) -> str:
    if not j.drive_date:
        return "Drive date not set"
    days = (j.drive_date - today).days
    when = f"Drive on {_day(j.drive_date)}"
    return (
        f"{when} · {days} days left"
        if days > 1
        else f"{when} · tomorrow"
        if days == 1
        else f"{when} · today"
        if days == 0
        else f"{when} · results due"
    )


# ---------- Job mails and checking a job ----------


@screens.get("/mails")
def mails(request: Request, db: Session = Depends(get_db)):
    jobs = db.scalars(select(Job).order_by(Job.id.desc()).limit(60)).all()
    return show(request, "mails", jobs=jobs, mode=settings().mail_mode)


def _waiting_run(db: Session, job: Job, kind: str) -> AgentRun | None:
    """The run that waits for staff on this job, if it waits for this kind of decision."""
    run = db.scalar(
        select(AgentRun).where(AgentRun.job_id == job.id, AgentRun.status == "waiting").order_by(AgentRun.id.desc())
    )
    return run if run and (run.pending or {}).get("kind") == kind else None


@screens.get("/jobs/{jid}")
def job_check(jid: int, request: Request, db: Session = Depends(get_db)):
    job = db.get(Job, jid) or _missing()
    run = _waiting_run(db, job, "confirm_job")
    fits = Counter(t.check_student(job.criteria, s)[0] for s in db.scalars(select(Student)))
    return show(request, "job", job=job, run=run if run and run.pending["kind"] == "confirm_job" else None, fits=fits)


@screens.post("/jobs/{jid}/correct")
def correct_job(
    jid: int,
    branches: str = Form(""),
    min_cgpa: str = Form(""),
    max_backlogs: str = Form(""),
    grad_year: str = Form(""),
    deadline: date | None = Form(None),
    drive_date: date | None = Form(None),
    venue: str = Form(""),
    db: Session = Depends(get_db),
    by: str = Depends(staff),
):
    """The officer corrects what the agent read, before confirming. Every change is logged."""
    job = db.get(Job, jid) or _missing()
    if job.status != "draft":
        raise HTTPException(409, "This job is already confirmed")
    new = {
        "branches": sorted({t.branch(b) for b in re.split(r"[,/ ]+", branches) if b.strip()}),
        "min_cgpa": t.number(min_cgpa),
        "max_backlogs": int(v) if (v := t.number(max_backlogs)) is not None else None,
        "grad_year": int(v) if (v := t.number(grad_year)) else None,
    }
    changed = [k for k in t.CRITERIA if new[k] != job.criteria.get(k)]
    job.criteria = {**job.criteria, **new}
    job.missing = [k for k in t.CRITERIA if job.criteria.get(k) in (None, [])]
    for k, v in (("deadline", deadline), ("drive_date", drive_date), ("venue", venue or None)):
        if v != getattr(job, k):
            setattr(job, k, v)
            changed.append(k)
    run = Run(db, "Job corrected", job_id=job.id, now=demo.agent_now(db))
    run.see(f"{by} corrected the {job.company} job")
    run.think(f"Changed: {', '.join(changed) or 'nothing'}. Now: {t.describe(job.criteria)}.")
    run.finish(f"{by} corrected {len(changed)} values")
    db.commit()
    return RedirectResponse(f"/panel/jobs/{jid}", status_code=303)


def _missing():
    raise HTTPException(404, "Not found")


# ---------- Drives ----------


@screens.get("/drives")
def drives(request: Request, db: Session = Depends(get_db)):
    jobs = db.scalars(select(Job).where(Job.status != "draft").order_by(Job.id.desc())).all()
    today_ = demo.agent_now(db).date()
    return show(request, "drives", rows=[{"job": j, "n": drive_counts(j), "left": _left(j, today_)} for j in jobs])


def stages(j: Job, today: date) -> list[dict]:
    apps = j.applications
    n = drive_counts(j)
    decided = any(a.decision != "pending" for a in apps)
    results = any(a.status in GOING[1:] for a in apps)
    past = bool(j.drive_date and j.drive_date < today)
    steps = [
        (
            "Job arrived",
            f"{'Mail' if j.source == 'mail' else 'Typed'} {_day(j.created_at)}" if j.created_at else "",
            True,
        ),
        ("Job checked", "By staff" if j.status != "draft" else "Waiting for you", j.status != "draft"),
        ("List approved", f"{n['invited']} invited" if decided else "Waiting for you", decided),
        (
            "Replies",
            f"{n['not_replied']} still to reply" if n["not_replied"] else "All replied",
            decided and not n["not_replied"],
        ),
        ("Preparation", f"{n['registered']} registered", past),
        ("Drive day", _day(j.drive_date) if j.drive_date else "Not set", past),
        ("Results", f"{n['verified']} verified offers" if results else "Upload after the drive", results),
    ]
    first_open = next((i for i, s in enumerate(steps) if not s[2]), len(steps))
    return [
        {"name": a, "note": b, "state": "done" if i < first_open else "now" if i == first_open else "later"}
        for i, (a, b, _) in enumerate(steps)
    ]


def _why_not(a: Application) -> str:
    failed = next((r for r in a.reasons if "does not meet" in r), "")
    return failed.split(":")[0] or "Other"


def columns(j: Job, today: date) -> dict:
    cfg = settings()
    approved = [a for a in j.applications if a.decision == "approved"]
    waiting, preparing = [], []
    for a in approved:
        s = a.student
        if a.status == "invited":
            alerted = bool(a.mentor_alerted_at)
            nxt = max((a.last_contact_at or datetime.min).date() + timedelta(days=cfg.reminder_every_days), today)
            waiting.append(
                {
                    "a": a,
                    "line": f"{a.reminders} reminder{'s' if a.reminders != 1 else ''} sent",
                    "next": f"{s.mentor_name or 'Mentor'} asked to call" if alerted else f"Next reminder {_day(nxt)}",
                    "alert": alerted,
                }
            )
        elif a.status in GOING:
            scores = [x for x in a.scores if x is not None]
            trend = " → ".join(str(x) for x in scores[-3:])
            missed = a.scores[-1:] == [None]
            preparing.append(
                {
                    "a": a,
                    "line": f"Practice {trend} out of 10" if trend else "No practice marked yet",
                    "next": "Missed the last practice set" if missed else _next_prep(a, today),
                    "alert": missed,
                }
            )
    not_eligible = Counter(_why_not(a) for a in j.applications if a.eligible == "no")
    return {
        "waiting": waiting,
        "preparing": preparing,
        "declined": sum(a.status == "declined" for a in approved),
        "not_eligible": not_eligible,
        "left_out": sum(a.decision == "rejected" and a.eligible != "no" for a in j.applications),
        "no_contact": sum(1 for a in approved if a.status == "suggested"),
    }


def _next_prep(a: Application, today: date) -> str:
    d = a.job.drive_date
    if d and (d - today).days <= settings().mock_days_before:
        return (
            "Mock interview done"
            if a.interview.get("feedback")
            else "Mock interview sent"
            if a.interview
            else "Drive soon"
        )
    return f"Mock interview on {_day(d - timedelta(days=settings().mock_days_before))}" if d else "Practising"


def coming_up(j: Job, today: date) -> list[dict]:
    """What the agent will do next for this drive, by date, from its own rules."""
    cfg, plan = settings(), Counter()
    for a in j.applications:
        if a.decision != "approved":
            continue
        last = a.last_contact_at.date() if a.last_contact_at else today
        if a.status == "invited" and a.reminders < cfg.reminder_max:
            plan[
                (
                    max(last + timedelta(days=cfg.reminder_every_days), today),
                    "reminder{s} to students who have not replied",
                )
            ] += 1
        if a.status == "registered" and j.drive_date and j.drive_date > today:
            nxt = max(last + timedelta(days=cfg.prep_every_days), today)
            if nxt < j.drive_date - timedelta(days=cfg.mock_days_before):
                plan[(nxt, "practice set{s}, missing skills first")] += 1
    if j.deadline and j.deadline >= today:
        plan[(j.deadline - timedelta(days=1), "last chance: mentors asked to call anyone silent")] += 0
    if j.drive_date and j.drive_date > today:
        plan[
            (j.drive_date - timedelta(days=cfg.mock_days_before), "mock interview question to every registered student")
        ] += 0
        plan[(j.drive_date - timedelta(days=1), "drive reminder: venue, time, two copies of resume")] += 0
    return [
        {
            "when": _day(d),
            "sort": d,
            "what": f"{n} {what.format(s='' if n == 1 else 's')}" if n else what[0].upper() + what[1:],
        }
        for (d, what), n in sorted(plan.items())
        if d >= today
    ][:6]


@screens.get("/drives/{jid}")
def drive(jid: int, request: Request, db: Session = Depends(get_db)):
    j = db.get(Job, jid) or _missing()
    today_ = demo.agent_now(db).date()
    shortlist = _waiting_run(db, j, "shortlist")
    rank = {"yes": 0, "unknown": 1, "no": 2}
    apps = sorted(j.applications, key=lambda a: (rank[a.eligible], -(a.match.get("score") or 0)))
    return show(
        request,
        "drive",
        job=j,
        n=drive_counts(j),
        stages=stages(j, today_),
        cols=columns(j, today_),
        upcoming=coming_up(j, today_),
        shortlist=shortlist,
        apps=apps,
        confirm=_waiting_run(db, j, "confirm_job") if j.status == "draft" else None,
    )


# ---------- Students ----------


def _current(st: Student) -> Application | None:
    """The student's drive that matters now: the latest one staff approved them for."""
    apps = [a for a in st.applications if a.decision == "approved"]
    return max(apps, key=lambda a: a.id) if apps else None


def student_card(st: Student) -> dict:
    """One student in plain words: where they are, how ready the profile is, and what the agent does next."""
    cfg, a = settings(), _current(st)
    prof = (st.profile or {}).get("completeness") or 0
    if st.cgpa is None:
        status, tone, nxt = "CGPA missing", "later", "Needs a CGPA before any drive can include them."
    elif not a:
        status, tone, nxt = "Not in a drive", "later", "Waits for the next job that fits."
    elif a.offer_verified:
        status, tone, nxt = f"Placed · {a.job.company}", "ok", "Nothing more. Done."
    elif a.status == "invited" and a.mentor_alerted_at:
        status, tone = f"Not replied · {a.reminders} reminders", "bad"
        nxt = f"{st.mentor_name or 'Their mentor'} was asked to call."
    elif a.status in ("invited", "suggested"):
        status, tone = f"Invited · {a.job.company}", "warn"
        nxt = f"Reminder every {cfg.reminder_every_days} days until they reply."
    elif a.status in GOING:
        status, tone = f"{a.status.capitalize()} · {a.job.company}", "ok"
        nxt = (
            f"Practice sets until the drive on {_day(a.job.drive_date)}."
            if a.job.drive_date and a.status == "registered"
            else "Waits for the drive results."
        )
    else:
        status, tone, nxt = f"{a.status.capitalize()} · {a.job.company}", "later", "Waits for the next job that fits."
    return {
        "s": st,
        "initials": "".join(w[0] for w in st.name.split()[:2]).upper(),
        "profile": prof,
        "status": status,
        "tone": tone,
        "next": nxt,
    }


def needs_person(cards: list[dict]) -> list[dict]:
    """Students the agent cannot move on its own, each with the reason."""
    out = []
    for c in cards:
        st = c["s"]
        if c["tone"] == "bad":
            out.append({**c, "why": "Silent after every reminder, so a person has to call.", "do": c["next"]})
        elif st.cgpa is None:
            out.append(
                {**c, "why": "The CGPA is missing, so no drive can include them.", "do": "Add it to the student list."}
            )
        elif not st.resume_text:
            out.append({**c, "why": f"No resume, so the profile is {c['profile']}%.", "do": "Ask them for a resume."})
    return out[:5]


FILTERS = {
    "all": ("All", lambda c: True),
    "drive": ("In a drive", lambda c: c["tone"] in ("ok", "warn", "bad") and not c["status"].startswith("Placed")),
    "silent": ("Not replied", lambda c: c["tone"] in ("warn", "bad")),
    "low": ("Profile under 50%", lambda c: c["profile"] < 50),
    "placed": ("Placed", lambda c: c["status"].startswith("Placed")),
}


@screens.get("/students")
def students(request: Request, q: str = "", show_only: str = "all", db: Session = Depends(get_db)):
    query = select(Student).order_by(Student.name)
    if q:
        query = query.where(or_(Student.name.ilike(f"%{q}%"), Student.roll.ilike(f"%{q}%")))
    cards = [student_card(st) for st in db.scalars(query.limit(300))]
    counts = {k: sum(map(f, cards)) for k, (_, f) in FILTERS.items()}
    keep = FILTERS.get(show_only, FILTERS["all"])[1]
    return show(
        request,
        "students",
        cards=[c for c in cards if keep(c)],
        counts=counts,
        ready=sum(c["profile"] >= 70 for c in cards),
        filters=[(k, label) for k, (label, _) in FILTERS.items()],
        show_only=show_only,
        q=q,
        needs=needs_person(cards),
    )


_QUOTE = re.compile(r"“(.+?)”", re.S)


def story(db: Session, s: Student) -> list[dict]:
    """Every message and step for this student, oldest first."""
    ids = [a.id for a in s.applications]
    runs = (
        db.scalars(select(AgentRun).where(AgentRun.application_id.in_(ids)).order_by(AgentRun.id)).all() if ids else []
    )
    events = []
    for a in s.applications:
        events.append(
            {
                "when": a.job.created_at,
                "kind": "step",
                "who": "Agent step",
                "text": f"{a.job.company}: {'; '.join(a.reasons) or 'no rules'}.",
            }
        )
        if a.decided_by:
            word = "Approved" if a.decision == "approved" else "Left out"
            events.append(
                {
                    "when": a.job.created_at,
                    "kind": "staff",
                    "who": a.decided_by,
                    "text": f"{word} for {a.job.company}{': ' + a.decision_note if a.decision_note else ''}.",
                }
            )
    for r in runs:
        for st in r.steps:
            if st["type"] == "see" and r.trigger == "Student reply":
                m = _QUOTE.search(st["text"])
                events.append(
                    {"when": r.started_at, "kind": "student", "who": s.name, "text": m.group(1) if m else st["text"]}
                )
            elif st["type"] == "call" and st["tool"] == "whatsapp" and "→" in st["output"]:
                m = _QUOTE.search(st["output"])
                to = "mentor" if "To mentor" in st["output"] else s.name.split()[0]
                events.append(
                    {
                        "when": r.started_at,
                        "kind": "agent",
                        "who": f"Agent to {to}, on WhatsApp",
                        "text": m.group(1) if m else st["output"],
                    }
                )
            elif st["type"] == "call" and st["tool"] in ("practice_checker", "outcome_recorder", "offer_verifier"):
                events.append({"when": r.started_at, "kind": "step", "who": "Agent step", "text": st["output"]})
            elif st["type"] == "block" or (st["type"] == "think" and r.trigger != "Student reply"):
                events.append({"when": r.started_at, "kind": "step", "who": "Agent", "text": st["text"]})
    return sorted(events, key=lambda e: e["when"] or datetime.min)


@screens.get("/students/{sid}")
def student(sid: int, request: Request, db: Session = Depends(get_db)):
    s = db.get(Student, sid) or _missing()
    return show(request, "student", s=s, events=story(db, s))


# ---------- Reports ----------


@screens.get("/report")
def report(request: Request, db: Session = Depends(get_db)):
    out = TOOLS["report_builder"].fn(db)[0]  # reading the report changes nothing, so it is not logged
    rows = out["drives"]
    season = [
        (len(rows), "Confirmed jobs"),
        (sum(r["invited"] for r in rows), "Invited"),
        (sum(r["registered"] for r in rows), "Registered"),
        (sum(r["selected"] for r in rows), "Selected"),
        (out["total"]["verified"], "Verified offers"),
    ]
    st = Counter(a.status for a in db.scalars(select(Application).where(Application.decision == "approved")))
    lost = [
        ("Did not reply", st["invited"]),
        ("Said no", st["declined"]),
        ("Absent on the day", st["absent"]),
        ("Not selected", st["rejected"]),
    ]
    top = max([n for _, n in lost] + [1])
    return show(request, "report", report=out, fees=settings(), season=season, lost=lost, top=top, invited=season[1][0])


# ---------- Agent: doing now, needs you, the drive, coming up, decisions and why ----------

QUIET_RUNS = ("Test day", "Staff reminder", "Report exported", "Routine")
TITLES = {
    "Job mail received": "Reading a job mail from {job}",
    "Job description received": "Reading a job from {job}",
    "Daily check": "Daily check for {student}",
    "Student reply": "Reading a reply from {student}",
    "Invitation": "Inviting {student} to {job}",
    "Drive results": "Recording the results of {job}",
    "Student list imported": "Reading the student list",
    "Readiness audit": "Running a readiness check",
    "Job corrected": "Staff corrected {job}",
}
DECISION_TAGS = {
    "Job mail received": ("Read a job", "warn"),
    "Job description received": ("Read a job", "warn"),
    "Daily check": ("Follow-up", "ok"),
    "Student reply": ("Answered a student", "ok"),
    "Invitation": ("Invitation", "ok"),
    "Drive results": ("Results", "ok"),
}


def _title(r: AgentRun) -> str:
    return TITLES.get(r.trigger, r.trigger).format(
        job=r.job.company if r.job else "a job", student=r.application.student.name if r.application else "a student"
    )


def _short(text: str) -> str:
    """One line, short enough to read at a glance; "Next step: x. Why: y" reads as "Chose x: y"."""
    text = re.sub(r"^Next step: ([\w ]+)\. Why: ", r"Chose \1: ", text.split("\n")[0])
    return text if len(text) <= 110 else text[:107].rstrip() + "…"


def doing_now(runs: list[AgentRun]) -> dict | None:
    """The latest real piece of work, step by step: done steps, the one running, and what comes next."""
    r = next((r for r in runs if r.trigger not in QUIET_RUNS), None)
    if not r:
        return None
    steps = [
        {"text": _short(st.get("output") or st["text"] if st["type"] == "call" else st["text"]), "state": "done"}
        for st in r.steps
        if st["type"] in ("see", "think", "call", "block", "done")
    ][-5:]
    if r.status == "running" and steps:
        steps[-1]["state"] = "now"
    if r.status == "waiting":
        steps.append({"text": "Then: waits for you", "state": "later"})
    return {"run": r, "title": _title(r), "steps": steps, "live": r.status in ("running", "waiting")}


def pipeline(j: Job) -> list[dict]:
    """Where every student of one drive is, from first check to drive day."""
    apps = j.applications
    going = [a for a in apps if a.decision == "approved" and a.status in GOING]
    return [
        {"n": len(apps), "label": "Checked"},
        {"n": sum(a.eligible == "yes" for a in apps), "label": "Can apply"},
        {"n": drive_counts(j)["invited"], "label": "Invited"},
        {"n": len(going), "label": "Registered"},
        {"n": sum(bool(a.scores) for a in going), "label": "Practising", "tone": "ok"},
        {"n": _day(j.drive_date) if j.drive_date else "Not set", "label": "Drive day", "tone": "later"},
    ]


def decisions(runs: list[AgentRun], since: datetime) -> list[dict]:
    """Today's choices the agent made on its own, each with the reason it wrote down."""
    out = []
    for r in runs:
        if r.started_at < since or r.trigger not in DECISION_TAGS:
            continue
        # The reason it wrote down; a daily check keeps it in what its tool said.
        why = [st["text"] for st in r.steps if st["type"] == "think"] or [
            st["output"] for st in r.steps if st["type"] == "call" and st.get("output")
        ]
        if why:
            tag, tone = DECISION_TAGS[r.trigger]
            out.append({"tag": tag, "tone": tone, "who": who(r), "why": _short(why[-1]), "run": r})
        if len(out) == 4:
            break
    return out


@screens.get("")
def agent(request: Request, db: Session = Depends(get_db)):
    """The landing page: what the agent is doing now, what needs you, and why it decided what it did."""
    now = demo.agent_now(db)
    runs = recent_runs(db, 300)
    drives = db.scalars(select(Job).where(Job.status == "confirmed").order_by(Job.drive_date)).all()
    upcoming = [j for j in drives if not j.drive_date or j.drive_date >= now.date()]
    focus = upcoming[0] if upcoming else None
    plan = sorted(
        ({**u, "job": j.company} for j in upcoming for u in coming_up(j, now.date())),
        key=lambda u: u["sort"],
    )[:5]
    needs = needs_you(db)
    return show(
        request,
        "agent",
        now=now,
        doing=doing_now(runs),
        needs=needs,
        focus=focus,
        pipe=pipeline(focus) if focus else [],
        silent=drive_counts(focus)["not_replied"] if focus else 0,
        plan=plan,
        decisions=decisions(runs, datetime.combine(now.date(), time())),
        mode=loop.auto_mode(),
        every=settings().routine_minutes,
    )


@screens.post("/mode")
def switch_mode(auto: str = Form(...), db: Session = Depends(get_db), by: str = Depends(staff)):
    """Staff choose: the agent asks before each job and list (approval mode), or decides clear ones itself."""
    loop.set_auto_mode(auto == "on", by, demo.agent_now(db))
    return RedirectResponse("/panel", status_code=303)


# ---------- one company: its profile here and the questions it asked ----------


@screens.get("/companies/{cid}")
def company(cid: int, request: Request, db: Session = Depends(get_db)):
    c = db.get(Company, cid) or _missing()
    jobs = sorted(c.jobs, key=lambda j: j.id, reverse=True)
    asked = t.company_questions(db, c.id)
    rounds = {r: [q for q in asked if q.round == r] for r in t.ROUNDS}
    apps = [a for j in jobs if j.status != "draft" for a in j.applications]
    numbers = [
        (sum(j.status != "draft" for j in jobs), "Drives here"),
        (sum(a.decision == "approved" for a in apps), "Invited"),
        (sum(a.status in ("selected", "offer") for a in apps), "Selected"),
        (sum(a.offer_verified for a in apps), "Verified offers"),
        (len(asked), "Questions asked"),
    ]
    return show(request, "company", c=c, jobs=jobs, rounds=rounds, numbers=numbers, latest=jobs[0] if jobs else None)


@screens.post("/companies/{cid}/questions")
def add_question(
    cid: int, round: str = Form(...), text: str = Form(...), db: Session = Depends(get_db), by: str = Depends(staff)
):
    """Staff add a question the company asked, from a past paper or their own notes."""
    c = db.get(Company, cid) or _missing()
    text = " ".join(text.split())[:300]
    if round in t.ROUNDS and len(text) >= 8:
        db.add(
            Question(
                skill=round.title(),
                kind="asked",
                text=text,
                company_id=c.id,
                round=round,
                source=f"Added by {by}",
                asked_on=demo.agent_now(db).date(),
            )
        )
        db.commit()
    return RedirectResponse(f"/panel/companies/{c.id}#asked", status_code=303)
