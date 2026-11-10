"""Load a static GTFS feed (zip or directory) into Postgres.

The whole load runs in ONE transaction: DELETE the old rows, COPY the new ones, record a
feed_versions row, commit. Readers keep seeing the previous feed until commit, and DELETE
(unlike TRUNCATE) doesn't take a lock that would block the MCP server mid-load.
"""

import csv
import hashlib
import io
import time
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import httpx
import structlog
from psycopg import Connection, sql
from psycopg.types.json import Jsonb

from yyc_transit.db import queries
from yyc_transit.gtfs_time import CALGARY_TZ, parse_gtfs_time

log = structlog.get_logger()

Converter = Callable[[str | None], object]


# --- Pure helpers (unit-tested without a database) -----------------------------------


def parse_date(value: str) -> date:
    """GTFS 'YYYYMMDD' -> date."""
    if len(value) != 8 or not value.isdigit():
        raise ValueError(f"Invalid GTFS date: {value!r}")
    return date(int(value[:4]), int(value[4:6]), int(value[6:]))


def nullable_time(value: str | None) -> int | None:
    """GTFS time -> seconds since service-day start; blank (non-timepoint) -> None."""
    return parse_gtfs_time(value) if value else None


def _text(value: str | None) -> str | None:
    return value or None


def _int(value: str | None) -> int | None:
    return int(value) if value else None


def _float(value: str | None) -> float | None:
    return float(value) if value else None


def _bool(value: str | None) -> bool:
    return value == "1"


def _date(value: str | None) -> date | None:
    return parse_date(value) if value else None


def _zip_member(zf: zipfile.ZipFile, filename: str) -> str | None:
    """Find `filename` in the zip, even if the feed was zipped inside a folder."""
    for name in zf.namelist():
        if name == filename or name.endswith(f"/{filename}"):
            return name
    return None


def read_csv(source: Path, filename: str, *, required: bool = True) -> Iterator[dict[str, str]]:
    """Yield the rows of one GTFS file from a zip or a directory, as stripped strings."""

    def rows(text: io.TextIOBase | io.TextIOWrapper) -> Iterator[dict[str, str]]:
        reader = csv.reader(text)
        header = [h.strip() for h in next(reader, [])]
        for record in reader:
            if not any(cell.strip() for cell in record):
                continue  # blank line
            yield {k: v.strip() for k, v in zip(header, record, strict=False)}

    if source.is_dir():
        path = source / filename
        if not path.exists():
            if required:
                raise FileNotFoundError(f"{filename} missing from {source}")
            return
        with path.open(encoding="utf-8-sig", newline="") as f:
            yield from rows(f)
        return

    with zipfile.ZipFile(source) as zf:
        member = _zip_member(zf, filename)
        if member is None:
            if required:
                raise FileNotFoundError(f"{filename} missing from {source}")
            return
        with zf.open(member) as raw:
            yield from rows(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))


def feed_sha256(source: Path) -> str:
    """Content hash of a feed zip, or of every .txt file in a feed directory."""
    digest = hashlib.sha256()
    files = sorted(source.glob("*.txt")) if source.is_dir() else [source]
    for path in files:
        if source.is_dir():
            digest.update(path.name.encode())
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
    return digest.hexdigest()


# --- File -> table mapping ---------------------------------------------------------


@dataclass(frozen=True)
class FileSpec:
    filename: str
    table: str
    # (csv column, db column, converter)
    columns: tuple[tuple[str, str, Converter], ...]
    required: bool = True
    # Optional per-row fix-up applied before conversion.
    prepare: Callable[[dict[str, str]], dict[str, str]] | None = None


def _default_agency_id(row: dict[str, str]) -> dict[str, str]:
    # agency_id is optional in single-agency feeds (Calgary's omits it); the name is the
    # only stable identifier left, so use it as the key.
    if not row.get("agency_id"):
        return {**row, "agency_id": row.get("agency_name", "")}
    return row


def _same(*cols: tuple[str, Converter]) -> tuple[tuple[str, str, Converter], ...]:
    return tuple((name, name, conv) for name, conv in cols)


_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

FILE_SPECS = (
    FileSpec(
        "agency.txt",
        "agency",
        _same(
            ("agency_id", _text),
            ("agency_name", _text),
            ("agency_url", _text),
            ("agency_timezone", _text),
        ),
        prepare=_default_agency_id,
    ),
    FileSpec(
        "routes.txt",
        "routes",
        _same(
            ("route_id", _text),
            ("agency_id", _text),
            ("route_short_name", _text),
            ("route_long_name", _text),
            ("route_type", _int),
        ),
    ),
    # Copied into a temp table first, then INSERT ... SELECT builds the PostGIS point.
    FileSpec(
        "stops.txt",
        "stops_stage",
        _same(
            ("stop_id", _text),
            ("stop_code", _text),
            ("stop_name", _text),
            ("stop_lat", _float),
            ("stop_lon", _float),
            ("location_type", _int),
            ("parent_station", _text),
        ),
    ),
    # calendar.txt is optional in GTFS when every service is listed in calendar_dates.txt.
    FileSpec(
        "calendar.txt",
        "calendar",
        _same(
            ("service_id", _text),
            *((day, _bool) for day in _DAYS),
            ("start_date", _date),
            ("end_date", _date),
        ),
        required=False,
    ),
    FileSpec(
        "calendar_dates.txt",
        "calendar_dates",
        _same(("service_id", _text), ("date", _date), ("exception_type", _int)),
        required=False,
    ),
    FileSpec(
        "trips.txt",
        "trips",
        _same(
            ("trip_id", _text),
            ("route_id", _text),
            ("service_id", _text),
            ("trip_headsign", _text),
            ("direction_id", _int),
            ("block_id", _text),
            ("shape_id", _text),
        ),
    ),
    FileSpec(
        "stop_times.txt",
        "stop_times",
        (
            ("trip_id", "trip_id", _text),
            ("stop_sequence", "stop_sequence", _int),
            ("stop_id", "stop_id", _text),
            ("arrival_time", "arrival_s", nullable_time),
            ("departure_time", "departure_s", nullable_time),
        ),
    ),
)


def _copy_file(conn: Connection, source: Path, spec: FileSpec) -> int:
    """COPY one GTFS file into its table. Returns the number of rows written."""
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(spec.table),
        sql.SQL(", ").join(sql.Identifier(db_col) for _, db_col, _ in spec.columns),
    )
    count = 0
    with conn.cursor() as cur, cur.copy(statement) as copy:
        for raw in read_csv(source, spec.filename, required=spec.required):
            row = spec.prepare(raw) if spec.prepare else raw
            copy.write_row([conv(row.get(csv_col)) for csv_col, _, conv in spec.columns])
            count += 1
    return count


# --- Public API --------------------------------------------------------------------


def load_feed(conn: Connection, source: Path) -> int:
    """Load the feed at `source` and return its feed_version id.

    If the feed is identical to the latest one loaded, nothing is changed and the
    existing id is returned (the nightly job usually downloads the same zip).
    """
    started = time.perf_counter()
    sha256 = feed_sha256(source)
    latest = conn.execute(queries.LATEST_FEED_VERSION).fetchone()
    if latest is not None and latest[1] == sha256:
        log.info("static_ingest.skipped", reason="unchanged", feed_version=latest[0])
        return latest[0]

    with conn.transaction():
        for table in queries.GTFS_TABLES:
            conn.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier(table)))
        conn.execute(queries.CREATE_STOPS_STAGE)

        counts: dict[str, int] = {}
        for spec in FILE_SPECS:
            counts[spec.table] = _copy_file(conn, source, spec)

        staged_stops = counts.pop("stops_stage")
        counts["stops"] = conn.execute(queries.INSERT_STOPS_FROM_STAGE).rowcount
        if counts["stops"] != staged_stops:
            log.warning(
                "static_ingest.stops_without_coords", skipped=staged_stops - counts["stops"]
            )

        orphans = conn.execute(queries.ORPHAN_COUNTS).fetchone()
        if orphans is not None and any(orphans):
            log.warning(
                "static_ingest.orphans",
                stop_times_without_trip=orphans[0],
                stop_times_without_stop=orphans[1],
                trips_without_route=orphans[2],
            )

        date_range = conn.execute(queries.FEED_DATE_RANGE).fetchone()
        start, end = date_range if date_range is not None else (None, None)
        load_seconds = round(time.perf_counter() - started, 2)
        inserted = conn.execute(
            queries.INSERT_FEED_VERSION,
            {
                "sha256": sha256,
                "source": str(source),
                "start": start,
                "end": end,
                "row_counts": Jsonb(counts),
                "load_seconds": load_seconds,
            },
        ).fetchone()
        assert inserted is not None
        feed_version: int = inserted[0]

    log.info(
        "static_ingest.done",
        feed_version=feed_version,
        seconds=load_seconds,
        feed_start=str(start),
        feed_end=str(end),
        **counts,
    )
    return feed_version


def download_feed(url: str, dest_dir: Path) -> Path:
    """Download the static GTFS zip to dest_dir and return its path."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"gtfs-{datetime.now(CALGARY_TZ):%Y%m%d}.zip"
    partial = dest.with_suffix(".zip.part")
    started = time.perf_counter()
    headers = {"User-Agent": "yyc-transit-mcp"}
    with (
        httpx.stream("GET", url, follow_redirects=True, timeout=120, headers=headers) as r,
        partial.open("wb") as f,
    ):
        r.raise_for_status()
        for chunk in r.iter_bytes(1 << 20):
            f.write(chunk)
    partial.replace(dest)  # never leave a half-written zip under the final name
    log.info(
        "static_ingest.downloaded",
        path=str(dest),
        mb=round(dest.stat().st_size / 1e6, 1),
        seconds=round(time.perf_counter() - started, 1),
    )
    return dest
