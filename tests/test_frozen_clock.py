"""YYC_TRANSIT_NOW freezes the server clock so evals see one consistent moment."""

from datetime import datetime, timedelta

import pytest

from yyc_transit.gtfs_time import CALGARY_TZ
from yyc_transit.server import _now


def test_real_clock_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("YYC_TRANSIT_NOW", raising=False)
    assert abs(_now() - datetime.now(CALGARY_TZ)) < timedelta(seconds=5)


def test_frozen_clock_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YYC_TRANSIT_NOW", "2026-11-10T05:30:00+00:00")
    now = _now()
    assert now == datetime(2026, 11, 9, 23, 30, tzinfo=CALGARY_TZ)
    assert now.utcoffset() == timedelta(hours=-6)


def test_frozen_clock_rejects_naive_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YYC_TRANSIT_NOW", "2026-11-10T05:30:00")
    with pytest.raises(ValueError, match="timezone"):
        _now()
