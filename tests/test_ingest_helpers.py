"""Fast tests for the pure helpers behind the static loader (no database)."""

import zipfile
from datetime import date
from pathlib import Path

import pytest

from yyc_transit.ingest.static_gtfs import (
    feed_sha256,
    nullable_time,
    parse_date,
    read_csv,
)


def test_parse_date() -> None:
    assert parse_date("20261111") == date(2026, 11, 11)


@pytest.mark.parametrize("value", ["", "2026-11-11", "2026111"])
def test_parse_date_rejects_invalid(value: str) -> None:
    with pytest.raises(ValueError):
        parse_date(value)


def test_nullable_time() -> None:
    assert nullable_time("25:05:00") == 90300
    # Non-timepoint stops may leave times blank.
    assert nullable_time("") is None
    assert nullable_time(None) is None


def _zip_dir(src: Path, dest: Path) -> Path:
    with zipfile.ZipFile(dest, "w") as zf:
        for f in src.glob("*.txt"):
            zf.write(f, f.name)
    return dest


def test_zip_and_directory_give_same_rows(gtfs_mini_dir: Path, tmp_path: Path) -> None:
    zipped = _zip_dir(gtfs_mini_dir, tmp_path / "feed.zip")
    assert list(read_csv(zipped, "stop_times.txt")) == list(
        read_csv(gtfs_mini_dir, "stop_times.txt")
    )


def test_zip_with_files_in_subfolder(gtfs_mini_dir: Path, tmp_path: Path) -> None:
    dest = tmp_path / "nested.zip"
    with zipfile.ZipFile(dest, "w") as zf:
        for f in gtfs_mini_dir.glob("*.txt"):
            zf.write(f, f"gtfs/{f.name}")
    assert len(list(read_csv(dest, "routes.txt"))) == 2


def test_read_csv_strips_bom_and_whitespace(tmp_path: Path) -> None:
    (tmp_path / "routes.txt").write_bytes(b"\xef\xbb\xbfroute_id, route_short_name\r\nR3, 3 \r\n")
    assert list(read_csv(tmp_path, "routes.txt")) == [{"route_id": "R3", "route_short_name": "3"}]


def test_read_csv_missing_optional_file(tmp_path: Path) -> None:
    assert list(read_csv(tmp_path, "calendar_dates.txt", required=False)) == []


def test_read_csv_missing_required_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        list(read_csv(tmp_path, "stops.txt"))


def test_feed_sha256_same_for_same_content(gtfs_mini_dir: Path, tmp_path: Path) -> None:
    assert feed_sha256(gtfs_mini_dir) == feed_sha256(gtfs_mini_dir)
    other = tmp_path / "other"
    other.mkdir()
    (other / "agency.txt").write_text("agency_id\nX\n")
    assert feed_sha256(other) != feed_sha256(gtfs_mini_dir)
