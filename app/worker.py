"""Background worker: runs the main agent's routine (inbox, daily checks, staff reminders), then sleeps.
python -m app.worker"""

import logging
import time
from datetime import datetime

from app import db, llm
from app.agent import main as main_agent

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


def main(every_seconds: int = 900):
    logging.basicConfig(level=logging.INFO)
    db.init()
    log.info("model: %s", llm.describe())
    while True:
        if (out := run_once()) and any(out.values()):
            log.info("routine: %s", out)
        time.sleep(every_seconds)


if __name__ == "__main__":
    main()
