#!/usr/bin/env python3
"""Start RQ worker for CTH scan queue."""

import logging
import sys
import threading
import time
from pathlib import Path

# Ensure repo root is on sys.path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from redis import Redis
from rq import Worker

from scanner.config import DATAROOM_AGENT_SWEEP_INTERVAL_SECONDS, REDIS_URL, RQ_QUEUE_NAME

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _agent_timeout_sweep_loop(redis_conn: Redis, interval_seconds: int) -> None:
    from app.agent import sweep_agent_timeouts

    while True:
        time.sleep(interval_seconds)
        try:
            failed = sweep_agent_timeouts(redis_conn)
            if failed:
                logger.info("Marked %d overdue agent jobs as failed", failed)
        except Exception:
            logger.exception("Agent timeout sweep failed")


def main():
    redis_conn = Redis.from_url(REDIS_URL)
    interval = DATAROOM_AGENT_SWEEP_INTERVAL_SECONDS
    if interval > 0:
        thread = threading.Thread(
            target=_agent_timeout_sweep_loop,
            args=(redis_conn, interval),
            daemon=True,
            name="agent-timeout-sweep",
        )
        thread.start()
        logger.info(
            "Agent timeout sweep thread started (every %s seconds)", interval
        )
    worker = Worker([RQ_QUEUE_NAME], connection=redis_conn)
    worker.work(with_scheduler=False)


if __name__ == "__main__":
    main()