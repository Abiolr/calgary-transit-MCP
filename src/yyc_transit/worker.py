"""Always-on worker: nightly static ingest + realtime polling.

If this process sleeps, delay history gets gaps and reliability numbers are wrong.
Deploy it on an always-on host.
"""

import tempfile
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import httpx
import structlog
from apscheduler.schedulers.blocking import BlockingScheduler

from yyc_transit.config import get_settings
from yyc_transit.db.pool import get_pool
from yyc_transit.ingest.static_gtfs import download_feed, load_feed
from yyc_transit.log import configure_logging
from yyc_transit.realtime.feeds import fetch_feed
from yyc_transit.realtime.poller import poll_once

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


@lru_cache
def _http() -> httpx.Client:
    # One client for the process: keeps connections to the portal alive between polls.
    return httpx.Client(headers={"User-Agent": "yyc-transit-mcp"}, follow_redirects=True)


def run_realtime_poll() -> None:
    try:
        with get_pool().connection() as conn:
            counts = poll_once(
                conn, lambda url: fetch_feed(url, _http()), get_settings(), datetime.now(UTC)
            )
        log.info("rt_poll.done", **counts)
    except Exception:
        # A bad poll must not kill the scheduler; the next one runs in 30 s.
        log.exception("rt_poll.failed")


def ensure_static_feed() -> None:
    """The poller can't match anything without a schedule, so load one on first start."""
    with get_pool().connection() as conn:
        loaded = conn.execute("SELECT EXISTS (SELECT 1 FROM feed_versions)").fetchone()
    if not (loaded and loaded[0]):
        log.info("static_ingest.first_run")
        run_static_ingest()


def main() -> None:
    configure_logging()
    settings = get_settings()
    ensure_static_feed()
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
