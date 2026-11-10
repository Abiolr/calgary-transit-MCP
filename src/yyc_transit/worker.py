"""Always-on worker: nightly static ingest + realtime polling.

If this process sleeps, delay history gets gaps and reliability numbers are wrong.
Deploy it on an always-on host.
"""

import tempfile
from pathlib import Path

import structlog
from apscheduler.schedulers.blocking import BlockingScheduler

from yyc_transit.config import get_settings
from yyc_transit.db.pool import get_pool
from yyc_transit.ingest.static_gtfs import download_feed, load_feed
from yyc_transit.log import configure_logging

log = structlog.get_logger()


def run_static_ingest() -> None:
    log.info("static_ingest.start")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = download_feed(get_settings().gtfs_static_url, Path(tmp))
            with get_pool().connection() as conn:
                load_feed(conn, zip_path)
    except Exception:
        # Keep the worker alive: the poller must keep running on yesterday's schedule.
        log.exception("static_ingest.failed")


def run_realtime_poll() -> None:
    # TODO (week 2): poll_once, log counts and duration
    log.info("rt_poll.tick")


def main() -> None:
    configure_logging()
    settings = get_settings()
    scheduler = BlockingScheduler(timezone=settings.timezone)
    scheduler.add_job(run_static_ingest, "cron", hour=3, minute=17, id="static_ingest")
    scheduler.add_job(
        run_realtime_poll,
        "interval",
        seconds=settings.rt_poll_seconds,
        id="rt_poll",
        max_instances=1,
        coalesce=True,
    )
    log.info("worker.start", poll_seconds=settings.rt_poll_seconds)
    scheduler.start()


if __name__ == "__main__":
    main()
