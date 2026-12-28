"""Load the sample college so the panel has something to show.

python -m scripts.seed_demo            sample students, practice bank, and the sample inbox read by the main agent
python -m scripts.seed_demo --days 8   also confirm the job, approve the list and play eight days of the drive

It refuses to run on a database that already has students.
"""

import argparse
from datetime import datetime, time, timedelta

from sqlalchemy import func, select

from app import db, demo
from app.agent import loop
from app.models import AgentRun, Job, Student


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0, help="days of the drive to play after approving the list")
    args = ap.parse_args()
    db.init()
    s = db.session()
    if s.scalar(select(func.count(Student.id))):
        raise SystemExit("This database already has students. Use an empty database for the demo.")
    start = datetime.combine(datetime.now().date() - timedelta(days=args.days), time(10))
    demo.load(s, start)
    if args.days:
        job_run = s.scalar(select(AgentRun).join(Job).where(AgentRun.status == "waiting", Job.company.like("Nova%")))
        loop.decide(s, job_run, True, "Demo officer", start)
        loop.decide(s, job_run, True, "Demo officer", start)  # the same run now waits for the list
        for _ in range(args.days):
            demo.play_day(s)
    print("Loaded the sample college. Open /panel.")


if __name__ == "__main__":
    main()
