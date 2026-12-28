"""The main agent: the routine that runs on its own, every few minutes.

1. Check the placement inbox; every new job mail becomes a draft job for the officer.
2. Run the daily check for every approved student whose check is due.
3. Note what is waiting for staff (jobs to confirm, lists to approve) and drives whose results have not
   been uploaded, so nothing is forgotten.

Each step is written to one "Routine" run; a routine that found nothing to do is not kept.
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import mail
from app.agent import loop
from app.agent.registry import Run
from app.models import AgentRun, Application, Job


def tick(db: Session, now: datetime) -> dict:
    run = Run(db, "Routine", now=now)
    run.see(f"Routine at {now:%d %b %H:%M}")
    started = []
    if mail.mode() != "off":
        for m in run.call("mail_reader", "Placement inbox", db):
            job_run = loop.new_job(db, m.text, {}, now, "mail", m)
            started.append(job_run.job.company)
        if started:
            run.think(f"New job mails from {', '.join(started)}: each waits for the officer to confirm.")
    due = loop.due_applications(db, now)
    checked = sum(loop.daily_check(db, a, now) is not None for a in due)
    if due:
        run.think(f"{len(due)} students due for their daily check; {checked} needed something today.")
    if all(st["type"] == "see" or (st["type"] == "call" and st["level"] == "info") for st in run.row.steps):
        db.delete(run.row)  # nothing happened: keep the log clean
    else:
        run.finish(f"{len(started)} new jobs, {checked} daily checks with work")
    _remind_staff(db, now)
    db.commit()
    return {"jobs": len(started), "checks": checked}


def _remind_staff(db: Session, now: datetime):
    """Once a day: what has waited for staff since yesterday, and drives without results."""
    today = datetime.combine(now.date(), datetime.min.time())
    if db.scalar(select(AgentRun.id).where(AgentRun.trigger == "Staff reminder", AgentRun.started_at >= today)):
        return
    notes = []
    old = now - timedelta(days=1)
    for r in db.scalars(select(AgentRun).where(AgentRun.status == "waiting", AgentRun.started_at <= old)):
        what = {"confirm_job": "a job to confirm", "shortlist": "a list to approve"}[r.pending["kind"]]
        notes.append(f"{r.job.company if r.job else 'A job'}: {what} since {r.started_at:%d %b}")
    finished = Application.status.in_(("attended", "absent", "rejected", "selected", "offer"))
    for j in db.scalars(
        select(Job).where(Job.status == "confirmed", Job.drive_date < now.date(), ~Job.applications.any(finished))
    ):
        notes.append(f"{j.company} drive was on {j.drive_date:%d %b}: results not uploaded yet")
    if notes:
        run = Run(db, "Staff reminder", now=now)
        for n in notes:
            run.think(n)
        run.finish(f"{len(notes)} {'thing' if len(notes) == 1 else 'things'} waiting for staff")
