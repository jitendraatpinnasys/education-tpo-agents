"""Staff API (imports, jobs, results, report) and the WhatsApp webhook.

There are no data-entry screens: colleges send spreadsheets as CSV, and job descriptions as text.
"""

import csv
import io
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import demo, messaging
from app.agent import loop
from app.agent import main as main_agent
from app.agent.registry import Run
from app.agent.tools import OUTCOMES, number
from app.config import settings
from app.db import get_db
from app.models import Job, Question, Student
from app.security import staff

api = APIRouter(prefix="/api", dependencies=[Depends(staff)])
hooks = APIRouter()


async def read_csv(f: UploadFile) -> list[dict]:
    text = (await f.read()).decode("utf-8-sig")
    return [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(io.StringIO(text))]


def _check(rows: list[dict], need: tuple[str, ...], row_rule) -> list[str]:
    """Problems with a file, so a wrong file never reaches the agent. Empty list = fine."""
    if not rows:
        return ["The file has no rows."]
    problems = [f"Missing column: {c}" for c in need if c not in rows[0]]
    for n, r in enumerate(rows, 2):
        if len(problems) >= 5:
            break
        problems += [f"Row {n}: {p}" for p in row_rule(r)]
    return problems


def _student_row(r: dict) -> list[str]:
    bad = [k for k in ("cgpa", "active_backlogs", "grad_year") if r.get(k) and number(r[k]) is None]
    out = [f"{', '.join(bad)} must be numbers"] if bad else []
    if (c := number(r.get("cgpa"))) is not None and c > 10:
        out.append("CGPA must be on a 10-point scale")
    return out + ([] if r.get("roll") else ["roll is empty"])


def check_students(rows: list[dict]) -> list[str]:
    return _check(rows, ("roll", "name", "branch"), _student_row)


def check_outcomes(rows: list[dict]) -> list[str]:
    def rule(r):
        o = r.get("outcome", "").lower()
        return [] if o in OUTCOMES else [f"outcome must be one of {', '.join(sorted(OUTCOMES))}, not “{o}”"]

    return _check(rows, ("roll", "outcome"), rule)


class JobForm:
    """A job description and what the officer typed beside it (typed fields win over what is read)."""

    def __init__(
        self,
        text: str = Form(...),
        company: str = Form(""),
        role: str = Form(""),
        deadline: date | None = Form(None),
        drive_date: date | None = Form(None),
        venue: str = Form(""),
    ):
        self.text = text
        self.typed = {"company": company, "role": role, "deadline": deadline, "drive_date": drive_date, "venue": venue}


@api.post("/students/import")
async def import_students(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """CSV: roll,name,branch,grad_year,cgpa,active_backlogs,language,phone,consent,mentor_name,mentor_phone,
    resume_text. Empty CGPA or backlogs stay unknown."""
    rows = await read_csv(file)
    if problems := check_students(rows):
        raise HTTPException(422, problems)
    return {"run": loop.import_students(db, rows, demo.agent_now(db)).id}


@api.post("/questions/import")
async def import_questions(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """CSV: skill,kind,text,options,answer. kind is mcq or interview; options are separated by |."""
    n = 0
    for r in await read_csv(file):
        db.add(
            Question(
                skill=r["skill"],
                kind=r.get("kind") or "mcq",
                text=r["text"],
                options=[o.strip() for o in r.get("options", "").split("|") if o.strip()],
                answer=(r.get("answer") or "").upper() or None,
            )
        )
        n += 1
    db.commit()
    return {"questions": n}


@api.post("/jobs")
def create_job(form: JobForm = Depends(), db: Session = Depends(get_db)):
    """A job description as text. It becomes a draft that the officer confirms in the panel."""
    run = loop.new_job(db, form.text, form.typed, demo.agent_now(db))
    return {"run": run.id, "job": run.job_id}


@api.post("/jobs/{jid}/outcomes")
async def outcomes(jid: int, file: UploadFile = File(...), by: str = Depends(staff), db: Session = Depends(get_db)):
    """CSV: roll,outcome,feedback,offer_letter. outcome: attended, absent, shortlisted, rejected, selected, offer."""
    job = db.get(Job, jid) or _missing("job")
    rows = await read_csv(file)
    if problems := check_outcomes(rows):
        raise HTTPException(422, problems)
    return {"run": loop.import_outcomes(db, job, rows, by, demo.agent_now(db)).id}


@api.post("/audit")
async def readiness_audit(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """The free readiness audit: same CSV as the student list. Nothing is saved and nobody is messaged."""
    rows = await read_csv(file)
    if problems := check_students(rows):
        raise HTTPException(422, problems)
    return loop.audit(db, rows, demo.agent_now(db))[1]


@api.get("/report")
def report(db: Session = Depends(get_db)):
    run = Run(db, "Report exported")
    out = run.call("report_builder", "Placement report", db)
    run.finish("Report exported")
    db.commit()
    return out


@api.post("/agent/run")
def run_routine(db: Session = Depends(get_db)):
    """Run the main agent's routine now: inbox, due daily checks, staff reminders."""
    return main_agent.tick(db, demo.agent_now(db))


def _missing(what: str):
    raise HTTPException(404, f"No such {what}")


@hooks.get("/webhooks/whatsapp", response_class=PlainTextResponse)
def verify(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
):
    if mode == "subscribe" and token and token == settings().whatsapp_verify_token:
        return challenge
    raise HTTPException(403, "Verification failed")


@hooks.post("/webhooks/whatsapp")
async def inbound(request: Request, db: Session = Depends(get_db)):
    body = await request.body()
    if not messaging.signature_ok(body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(401, "Bad signature")
    data = await request.json()
    handled = 0
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                text = (m.get("text") or {}).get("body") or (m.get("button") or {}).get("text")
                s = db.scalar(select(Student).where(Student.phone == m.get("from")))
                if s and text:
                    loop.handle_reply(db, s, text, datetime.now())
                    handled += 1
    return {"handled": handled}
