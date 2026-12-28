"""Background worker: runs the main agent's routine (inbox, daily checks, staff reminders), then sleeps.
python -m app.worker"""

import logging
import time
from datetime import datetime

from app import db, llm
from app.agent import main as main_agent
from app.config import settings

log = logging.getLogger("worker")


def run_once() -> dict:
    s = db.session()
    try:
        return main_agent.tick(s, datetime.now())
    except Exception:  # a bad night must not stop the worker
        s.rollback()
        log.exception("routine failed")
        return {}
    finally:
        s.close()


def main():
    logging.basicConfig(level=logging.INFO)
    db.init()
    every = settings().routine_minutes
    log.info("model: %s", llm.describe())
    log.info("routine every %d minute%s (ROUTINE_EVERY_MINUTES)", every, "s" if every != 1 else "")
    while True:
        if (out := run_once()) and any(out.values()):
            log.info("routine: %s", out)
        time.sleep(every * 60)


if __name__ == "__main__":
    main()
