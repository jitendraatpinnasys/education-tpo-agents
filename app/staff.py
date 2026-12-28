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

from app import demo, mail
from app.agent import tools as t
from app.agent.registry import TOOLS, Run
from app.config import settings
from app.db import get_db
from app.models import AgentRun, Application, Job, Student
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
        {"when": _day(d), "what": f"{n} {what.format(s='' if n == 1 else 's')}" if n else what[0].upper() + what[1:]}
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


@screens.get("/students")
def students(request: Request, q: str = "", branch: str = "", db: Session = Depends(get_db)):
    query = select(Student).order_by(Student.name)
    if q:
        query = query.where(or_(Student.name.ilike(f"%{q}%"), Student.roll.ilike(f"%{q}%")))
    if branch:
        query = query.where(Student.branch == branch)
    rows = db.scalars(query.limit(300)).all()
    branches = sorted({b for b in db.scalars(select(Student.branch)) if b})
    return show(request, "students", rows=rows, q=q, branch=branch, branches=branches)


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
    return show(request, "report", report=out, fees=settings())


# ---------- Automation: what starts the agent, with live numbers ----------


def _runs(db: Session, triggers: tuple[str, ...], since: datetime) -> tuple[AgentRun | None, int]:
    """The latest run of these workflows, and how many started since `since`."""
    q = select(AgentRun).where(AgentRun.trigger.in_(triggers))
    last = db.scalar(q.order_by(AgentRun.id.desc()))
    return last, len(db.scalars(q.where(AgentRun.started_at >= since)).all())


def _when(r: AgentRun | None, today: date) -> str:
    if not r:
        return "not run yet"
    return f"{r.started_at:%H:%M}" if r.started_at.date() == today else f"{_day(r.started_at)}, {r.started_at:%H:%M}"


def workflows(db: Session, now: datetime) -> list[dict]:
    """The five workflows, read from the agent's own record: what starts each, the last time and today's count."""
    cfg, today = settings(), now.date()
    start = datetime.combine(today, time())
    waiting = Counter(r.pending["kind"] for r in db.scalars(select(AgentRun).where(AgentRun.status == "waiting")))
    inbox = {"imap": cfg.imap_user or "IMAP_USER is not set", "folder": "test inbox folder"}.get(mail.mode())
    routine, _ = _runs(db, ("Routine",), start)
    jobs_last, jobs_today = _runs(db, ("Job mail received", "Job description received"), start)
    check_last, checks = _runs(db, ("Daily check",), start)
    reply_last, replies = _runs(db, ("Student reply",), start)
    result_last, _ = _runs(db, ("Drive results",), start)
    done = select(AgentRun.job_id).where(AgentRun.trigger == "Drive results", AgentRun.job_id.is_not(None))
    due = db.scalars(
        select(Job.company).where(Job.status == "confirmed", Job.drive_date < today, Job.id.not_in(done))
    ).all()
    return [
        {
            "kind": "auto",
            "starts": "New mail in the placement inbox",
            "how": f"Every 15 minutes, read only: {inbox}" if inbox else "Mail is off (MAIL_MODE=off)",
            "live": f"Last check: {_when(routine, today)} · {jobs_today} job{'s' if jobs_today != 1 else ''} today",
            "does": "Reads the mail and its PDF or Word file, picks out the job and checks the company",
            "tools": ("mail_reader", "jd_reader", "company_intel"),
            "end": "Stops for you",
            "end_line": "Confirm the job, or mark it fake",
            "waiting": waiting["confirm_job"],
            "last": jobs_last,
        },
        {
            "kind": "you",
            "starts": "You confirm a job",
            "how": "On Today or Job mails, after reading what the agent understood.",
            "live": f"{waiting['confirm_job']} job{'s' if waiting['confirm_job'] != 1 else ''} to check",
            "does": "Checks every student against the rules and lists who fits, with the reason for each",
            "tools": ("eligibility", "matcher", "shortlist"),
            "end": "Stops for you",
            "end_line": "Approve who is invited. Nobody is messaged before this",
            "waiting": waiting["shortlist"],
            "last": None,
        },
        {
            "kind": "time",
            "starts": "Once a day for each student",
            "how": f"Every approved student in a running drive. "
            f"Never {cfg.quiet_from_hour}:00 to {cfg.quiet_until_hour}:00.",
            "live": f"Last: {_when(check_last, today)} · {checks} checked today",
            "does": "Picks one step per student: a reminder, a practice set, a mock interview, "
            "a drive reminder or a mentor call",
            "tools": ("follow_up", "prep_coach", "mock_interview", "drive_reminder", "mentor_alert"),
            "end": "Runs on its own",
            "end_line": f"At most {cfg.reminder_max} reminders to a student",
            "waiting": 0,
            "last": check_last,
        },
        {
            "kind": "auto",
            "starts": "A student replies on WhatsApp",
            "how": "Arrives the moment it is sent.",
            "live": f"Last: {_when(reply_last, today)} · {replies} repl{'ies' if replies != 1 else 'y'} today",
            "does": "Reads the reply: yes, no, a question, or practice answers",
            "tools": ("reply_reader", "practice_checker", "whatsapp"),
            "only": ("Student reply",),
            "end": "Ends on its own",
            "end_line": "Registers them, answers or marks; asks staff when unsure",
            "waiting": 0,
            "last": reply_last,
        },
        {
            "kind": "you",
            "starts": "You upload the results",
            "how": "A CSV after the drive, with offer letters.",
            "live": f"Waiting: {', '.join(due)}" if due else f"Last: {_when(result_last, today)}",
            "does": "Records each result; an offer counts only with its letter",
            "tools": ("outcome_recorder", "offer_verifier"),
            "end": "Ends on its own",
            "end_line": "The report updates; students not selected get a kind note",
            "waiting": len(due),
            "last": result_last,
        },
    ]


def _light(flows: list[dict], runs: list[AgentRun]) -> None:
    """For each workflow: its latest run that used one of its tools (those tools are lit), and for every tool
    what it said the last time it ran, so a tool that was not needed this time still shows its last result."""
    for f in flows:
        mine = [r for r in runs if not f.get("only") or r.trigger in f["only"]]
        calls = [(r, st) for r in mine for st in r.steps if st["type"] == "call" and st["tool"] in f["tools"]]
        f["run"] = calls[0][0] if calls else None
        last = {}
        for r, st in calls:
            last.setdefault(st["tool"], (r, st))
        f["chips"] = [
            {
                "name": TOOLS[tid].name,
                "lit": tid in last and last[tid][0] is f["run"],
                "result": (last[tid][1].get("output") or last[tid][1]["text"])[:70] if tid in last else "",
                "level": last[tid][1]["level"] if tid in last else "",
            }
            for tid in f["tools"]
        ]


@screens.get("")
def automation(request: Request, db: Session = Depends(get_db)):
    """The landing page: the five workflows drawn live from the agent's own record."""
    now = demo.agent_now(db)
    flows = workflows(db, now)
    _light(flows, recent_runs(db, 300))
    return show(request, "automation", flows=flows, day=agent_day(db, now), now=now)
