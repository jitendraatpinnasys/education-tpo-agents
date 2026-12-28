"""Agent details: the live flow, tools, activity and logs, for whoever looks after the agent. Also the
form posts the staff screens use (imports, decisions, test mode). The staff screens are in app/staff.py."""

from datetime import datetime, time
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app import demo
from app.agent import loop
from app.agent import main as main_agent
from app.agent.registry import TOOLS
from app.agent.tools import describe, missing_words
from app.api import JobForm, check_outcomes, check_students, read_csv
from app.config import settings
from app.db import get_db
from app.db import session as db_session
from app.models import AgentRun, Application, Job
from app.security import staff

panel = APIRouter(prefix="/panel", dependencies=[Depends(staff)])
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals["TOOLS"] = TOOLS
templates.env.globals["demo_mode"] = lambda: settings().demo_mode
templates.env.globals["describe"] = describe
templates.env.globals["missing_words"] = missing_words
templates.env.filters["tool_name"] = lambda tid: TOOLS[tid].name
# %-d (day without a leading zero) does not exist on Windows, so the day is filled in here.
templates.env.filters["date"] = lambda d, fmt: d.strftime(fmt.replace("%-d", str(d.day)))


def agent_status() -> str:
    """The header's one line: when the main agent last ran its routine."""
    s = db_session()
    try:
        last = s.scalar(select(AgentRun.started_at).order_by(AgentRun.id.desc()).limit(1))
    finally:
        s.close()
    return f"Agent is on · last worked {last:%d %b, %H:%M}" if last else "Agent is on · nothing done yet"


templates.env.globals["agent_status"] = agent_status
templates.env.globals["tool_defs"] = lambda: {
    t.id: {"name": t.name, "kind": t.kind, "does": t.does, "next": list(t.passes_to)} for t in TOOLS.values()
}


def recent_runs(db: Session, limit: int = 200) -> list[AgentRun]:
    q = select(AgentRun).options(
        joinedload(AgentRun.job), joinedload(AgentRun.application).joinedload(Application.student)
    )
    return list(db.scalars(q.order_by(AgentRun.id.desc()).limit(limit)).unique())


def who(r: AgentRun) -> str:
    if r.application:
        return r.application.student.name
    return r.job.company if r.job else "All students"


def stats(runs: list[AgentRun]) -> dict:
    today = datetime.combine(datetime.now().date(), time())
    todays = [r for r in runs if r.started_at >= today]
    calls = [st for r in todays for st in r.steps if st["type"] == "call"]
    per_tool = {tid: {"calls": 0, "failed": 0} for tid in TOOLS}
    for st in calls:
        if st["tool"] in per_tool:
            per_tool[st["tool"]]["calls"] += 1
            per_tool[st["tool"]]["failed"] += st["level"] == "error"
    per_tool["agent"]["calls"] = len(todays)
    return {
        "runs": len(todays),
        "calls": len(calls),
        "waiting": sum(r.status == "waiting" for r in runs),
        "failed": sum(st["level"] == "error" for st in calls),
        "blocked": sum(st["type"] == "block" for r in todays for st in r.steps),
        "tools": per_tool,
    }


# The agent's tasks, grouped the way placement staff think about them.
TASK_GROUPS = [
    (
        "jobs",
        "Jobs from mail",
        "Inbox read, job descriptions turned into criteria, companies looked up",
        ("mail_reader", "jd_reader", "company_intel"),
    ),
    ("students", "Students read", "Student lists and resumes read", ("student_reader", "profile_reader")),
    ("matching", "Matching", "Eligibility checked and skills compared", ("eligibility", "matcher")),
    (
        "people",
        "Waiting for a person",
        "Jobs to confirm, lists to approve, offers to verify, mentor alerts",
        ("shortlist", "offer_verifier", "mentor_alert"),
    ),
    ("messages", "Messages sent", "Invitations, reminders, practice and results on WhatsApp", ("whatsapp",)),
    ("replies", "Replies read", "Student messages understood", ("reply_reader",)),
    (
        "followup",
        "Follow-ups",
        "Students who have not replied, and drive-day reminders",
        ("follow_up", "drive_reminder"),
    ),
    (
        "prep",
        "Preparation",
        "Practice sets, marking and mock interviews",
        ("prep_coach", "practice_checker", "mock_interview"),
    ),
    (
        "results",
        "Results and reports",
        "Company results, reports and audits",
        ("outcome_recorder", "report_builder", "readiness_audit"),
    ),
]


def task_groups(runs: list[AgentRun]) -> list[dict]:
    """Counts today and the latest three tasks in each group; blocked instructions are their own group."""
    today = datetime.combine(datetime.now().date(), time())
    groups = [*TASK_GROUPS, ("blocked", "Blocked instructions", "Student messages that tried to change the rules", ())]
    out = {
        k: {"key": k, "label": lb, "about": ab, "tools": list(ts), "count": 0, "items": []} for k, lb, ab, ts in groups
    }
    of_tool = {t: k for k, _, _, ts in TASK_GROUPS for t in ts}
    for r in runs:  # newest first
        for st in reversed(r.steps):
            key = (
                "blocked"
                if st["type"] == "block"
                else of_tool.get(st["tool"])
                if st["type"] in ("call", "wait")
                else None
            )
            if not key:
                continue
            g = out[key]
            g["count"] += r.started_at >= today
            if len(g["items"]) < 3:
                g["items"].append({"who": who(r), "text": st["output"] or st["text"], "level": st["level"]})
    return list(out.values())


def page(request: Request, name: str, db: Session, **ctx):
    runs = ctx.pop("runs", None) or recent_runs(db)
    return templates.TemplateResponse(
        request, f"agent/{name}.html", {"view": name, "stats": stats(runs), "who": who, **ctx}
    )


@panel.get("/agent")
def flow(request: Request, db: Session = Depends(get_db)):
    jobs = db.scalars(select(Job).where(Job.status != "draft").order_by(Job.id.desc())).all()
    return page(request, "flow", db, jobs=jobs)


@panel.get("/feed")
def feed(db: Session = Depends(get_db)):
    """The latest runs with their steps, oldest first, for the live flow."""
    runs = recent_runs(db)
    counts = stats(runs)
    return {
        "stats": {k: counts[k] for k in ("runs", "calls", "waiting", "failed", "blocked")},
        "groups": task_groups(runs),
        "runs": [
            {
                "id": r.id,
                "who": who(r),
                "subject": r.job.company if r.job and r.application else "",
                "trigger": r.trigger,
                "status": r.status,
                "review": bool(r.pending and r.pending.get("kind") == "shortlist"),
                "steps": r.steps,
            }
            for r in runs[:25][::-1]
        ],
    }


def _answer(problems: list[str], ok) -> dict:
    return {"ok": False, "problems": problems} if problems else {"ok": True, "summary": ok()}


@panel.post("/import/students")
async def import_students(file: UploadFile = File(...), db: Session = Depends(get_db)):
    rows = await read_csv(file)
    return _answer(check_students(rows), lambda: loop.import_students(db, rows, demo.agent_now(db)).summary)


@panel.post("/import/job")
def import_job(form: JobForm = Depends(), db: Session = Depends(get_db)):
    problems = [] if len(form.text.split()) >= 5 else ["Paste the job description (at least a few lines)."]
    return _answer(problems, lambda: loop.new_job(db, form.text, form.typed, demo.agent_now(db)).trigger)


@panel.post("/import/outcomes")
async def import_outcomes(
    job_id: int = Form(...), file: UploadFile = File(...), db: Session = Depends(get_db), by: str = Depends(staff)
):
    job, rows = db.get(Job, job_id), await read_csv(file)
    problems = check_outcomes(rows) if job else ["Choose a drive."]
    return _answer(problems, lambda: loop.import_outcomes(db, job, rows, by, demo.agent_now(db)).summary)


@panel.post("/import/audit")
async def import_audit(file: UploadFile = File(...), db: Session = Depends(get_db)):
    rows = await read_csv(file)
    return _answer(check_students(rows), lambda: loop.audit(db, rows)[0].steps[-2]["output"])


@panel.get("/review/{rid}")
def review(rid: int, db: Session = Depends(get_db)):
    """Old links: a decision lives on its job or drive page now."""
    r = db.get(AgentRun, rid)
    if not r or not r.job:
        return RedirectResponse("/panel/today", status_code=303)
    kind = (r.pending or {}).get("kind")
    return RedirectResponse(f"/panel/{'jobs' if kind == 'confirm_job' else 'drives'}/{r.job_id}", status_code=303)


@panel.post("/run")
def run_routine(db: Session = Depends(get_db)):
    """Run the main agent's routine now (inbox, due daily checks, staff reminders)."""
    out = main_agent.tick(db, demo.agent_now(db))
    return {"ok": True, "summary": f"{out['jobs']} new jobs from mail, {out['checks']} daily checks with work"}


@panel.post("/review/{rid}")
async def review_submit(rid: int, request: Request, db: Session = Depends(get_db), by: str = Depends(staff)):
    form = await request.form()
    r = db.get(AgentRun, rid)
    if r and r.pending:
        picks = {a.id: f"pick-{a.id}" in form for a in r.job.applications}
        loop.decide(db, r, True, by, demo.agent_now(db), picks, str(form.get("note", ""))[:300])
    return RedirectResponse(f"/panel/drives/{r.job_id}" if r else "/panel/today", status_code=303)


@panel.post("/runs/{rid}/{choice}")
def decide(rid: int, choice: str, db: Session = Depends(get_db), by: str = Depends(staff)):
    r = db.get(AgentRun, rid)
    if not r or choice not in ("approve", "decline"):
        return RedirectResponse("/panel/today", status_code=303)
    loop.decide(db, r, choice == "approve", by, demo.agent_now(db))
    return RedirectResponse(
        f"/panel/drives/{r.job_id}" if choice == "approve" and r.job_id else "/panel/today", status_code=303
    )


@panel.get("/agent/tools")
def tools_view(request: Request, db: Session = Depends(get_db)):
    return page(request, "tools", db)


@panel.get("/agent/activity")
def activity(request: Request, status: str | None = None, db: Session = Depends(get_db)):
    runs = recent_runs(db)
    shown = [r for r in runs if not status or r.status == status][:60]
    return page(request, "activity", db, runs=runs, shown=shown, status=status)


@panel.get("/agent/logs")
def logs(request: Request, q: str = "", level: str = "", tool: str = "", db: Session = Depends(get_db)):
    runs = recent_runs(db, 500)
    rows = [{"run": r.id, "who": who(r), **st} for r in runs for st in reversed(r.steps)]
    needle = q.lower()
    rows = [
        x
        for x in rows
        if (not level or x["level"] == level)
        and (not tool or x["tool"] == tool)
        and (not needle or needle in f"{x['text']} {x['output']} {x['who']} {x['tool']}".lower())
    ][:400]
    return page(request, "logs", db, runs=runs, rows=rows, q=q, level=level, tool=tool)


@panel.post("/demo/day")
def demo_day(db: Session = Depends(get_db)):
    """Test mode only: move one day ahead."""
    if not settings().demo_mode:
        raise HTTPException(404, "Test mode is off")
    return demo.play_day(db)


@panel.post("/demo/load")
def demo_load(db: Session = Depends(get_db)):
    """Test mode only: sample students, practice bank and a job description, on an empty database."""
    if not settings().demo_mode:
        raise HTTPException(404, "Test mode is off")
    if db.scalar(select(Job.id).limit(1)):
        return {"loaded": False}
    demo.load(db)
    return {"loaded": True}
