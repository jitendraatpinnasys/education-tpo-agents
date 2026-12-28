"""Background worker: runs every due daily check, then sleeps. python -m app.worker"""

import logging
import time
from datetime import datetime

from app import db
from app.agent import loop

log = logging.getLogger("worker")


def run_once() -> int:
    s = db.session()
    try:
        now = datetime.now()
        done = 0
        for a in loop.due_applications(s, now):
            try:
                done += loop.daily_check(s, a, now) is not None
            except Exception:  # one student's failure must not stop the others
                s.rollback()
                log.exception("daily check failed for application %s", a.id)
        return done
    finally:
        s.close()


def main(every_seconds: int = 900):
    logging.basicConfig(level=logging.INFO)
    db.init()
    while True:
        if n := run_once():
            log.info("ran %s daily checks", n)
        time.sleep(every_seconds)


if __name__ == "__main__":
    main()
