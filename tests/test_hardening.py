"""Regression tests for the findings of the security/correctness audit.

Each test names the issue it pins down, so a future refactor that reintroduces
the bug fails loudly.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.predistribuce.const import TOMORROW_REQUIRED_AFTER_HOUR
from custom_components.predistribuce.coordinator import HdoData, _build_timeline
from custom_components.predistribuce.pre_api import (
    PreConnectionError,
    PreHdoApi,
    _complement_day,
    _decode,
    _minutes,
)

PRAGUE = ZoneInfo("Europe/Prague")


@pytest.fixture(autouse=True)
def _prague(monkeypatch):
    from homeassistant.util import dt as dt_util

    monkeypatch.setattr(dt_util, "get_default_time_zone", lambda: PRAGUE)


class TestDecodeIsForgiving:
    """A bogus charset from the server must not raise LookupError."""

    def test_unknown_charset_falls_back_to_utf8(self):
        assert _decode("čau".encode(), "x-bogus-42") == "čau"

    def test_missing_charset(self):
        assert _decode(b"hello", None) == "hello"

    def test_honours_a_real_charset(self):
        assert _decode("čau".encode("cp1250"), "cp1250") == "čau"

    def test_undecodable_bytes_do_not_raise(self):
        assert _decode(b"\xff\xfe", "utf-8")  # errors="replace"


class TestDegenerateWindow:
    """A zero-length NT range must not turn the whole day into NT."""

    def test_zero_length_is_ignored(self):
        assert _complement_day([("00:00", "00:00")]) == [
            {"start": "00:00", "end": "24:00", "tariff": "VT"}
        ]

    def test_zero_length_midday_is_ignored(self):
        assert _complement_day([("06:00", "06:00")]) == [
            {"start": "00:00", "end": "24:00", "tariff": "VT"}
        ]

    def test_reversed_range_still_clamps_to_midnight(self):
        assert _complement_day([("22:00", "02:00")]) == [
            {"start": "00:00", "end": "22:00", "tariff": "VT"},
            {"start": "22:00", "end": "24:00", "tariff": "NT"},
        ]


class TestMinutesValidation:
    """Minutes >= 60 used to be silently normalised into the next hour."""

    @pytest.mark.parametrize("value", ["1:75", "0:99", "25:00", "12:60", "-1:00"])
    def test_rejects_impossible_times(self, value):
        with pytest.raises(ValueError):
            _minutes(value)

    @pytest.mark.parametrize("value", ["00:00", "9:05", "23:59", "24:00"])
    def test_accepts_real_times(self, value):
        assert _minutes(value) >= 0


class TestOutboundUrlGuard:
    """Only https://(www.)predistribuce.cz may ever be contacted."""

    @pytest.mark.parametrize(
        "url",
        [
            "http://www.predistribuce.cz/x",  # plain HTTP
            "https://evil.example/x",
            "https://www.predistribuce.cz.evil.example/x",
            "file:///etc/passwd",
            "https://127.0.0.1/x",
        ],
    )
    def test_refuses_foreign_targets(self, url):
        with pytest.raises(PreConnectionError):
            PreHdoApi._assert_allowed(url)

    @pytest.mark.parametrize(
        "url",
        [
            "https://www.predistribuce.cz/cs/potrebuji-zaridit/zakaznici/stav-hdo/",
            "https://predistribuce.cz/cs/",
            "https://WWW.PREDISTRIBUCE.CZ/cs/",
        ],
    )
    def test_allows_the_real_site(self, url):
        PreHdoApi._assert_allowed(url)


def _data(fetched_at, days):
    return HdoData(fetched_at=fetched_at, days=days, timeline=_build_timeline(days))


class TestNeedsFetch:
    """The cache must actually be used; that was the point of the rewrite."""

    class _Coordinator:
        """Minimal stand-in exposing only what _needs_fetch touches."""

        from custom_components.predistribuce.coordinator import (
            PreHdoCoordinator as _Real,
        )

        _needs_fetch = _Real._needs_fetch

        def __init__(self, data):
            self.data = data

    def _coordinator(self, days, fetched_at):
        return self._Coordinator(_data(fetched_at, days))

    def test_skips_when_both_days_are_cached(self):
        today, tomorrow = date(2026, 8, 7), date(2026, 8, 8)
        days = {
            today: _complement_day([("00:00", "06:00")]),
            tomorrow: _complement_day([("00:00", "06:00")]),
        }
        coordinator = self._coordinator(days, datetime(2026, 8, 7, 8, 0, tzinfo=PRAGUE))
        assert not coordinator._needs_fetch(datetime(2026, 8, 7, 12, 0, tzinfo=PRAGUE))

    def test_missing_tomorrow_is_tolerated_before_the_evening(self):
        """PRE publishes tomorrow late; demanding it early killed the cache."""
        today = date(2026, 8, 7)
        days = {today: _complement_day([("00:00", "06:00")])}
        coordinator = self._coordinator(days, datetime(2026, 8, 7, 8, 0, tzinfo=PRAGUE))
        morning = datetime(
            2026, 8, 7, TOMORROW_REQUIRED_AFTER_HOUR - 1, 0, tzinfo=PRAGUE
        )
        assert not coordinator._needs_fetch(morning)

    def test_missing_tomorrow_forces_a_fetch_in_the_evening(self):
        today = date(2026, 8, 7)
        days = {today: _complement_day([("00:00", "06:00")])}
        coordinator = self._coordinator(days, datetime(2026, 8, 7, 8, 0, tzinfo=PRAGUE))
        evening = datetime(2026, 8, 7, TOMORROW_REQUIRED_AFTER_HOUR, 30, tzinfo=PRAGUE)
        assert coordinator._needs_fetch(evening)

    def test_fetches_on_a_new_day(self):
        today, tomorrow = date(2026, 8, 7), date(2026, 8, 8)
        days = {
            today: _complement_day([("00:00", "06:00")]),
            tomorrow: _complement_day([("00:00", "06:00")]),
        }
        coordinator = self._coordinator(days, datetime(2026, 8, 7, 8, 0, tzinfo=PRAGUE))
        assert coordinator._needs_fetch(datetime(2026, 8, 8, 0, 5, tzinfo=PRAGUE))

    def test_fetches_when_the_cache_is_marked_stale(self):
        today, tomorrow = date(2026, 8, 7), date(2026, 8, 8)
        days = {
            today: _complement_day([("00:00", "06:00")]),
            tomorrow: _complement_day([("00:00", "06:00")]),
        }
        coordinator = self._coordinator(days, datetime(2026, 8, 7, 8, 0, tzinfo=PRAGUE))
        coordinator.data.stale = True
        assert coordinator._needs_fetch(datetime(2026, 8, 7, 12, 0, tzinfo=PRAGUE))

    def test_fetches_when_there_is_nothing_cached(self):
        assert self._Coordinator(None)._needs_fetch(
            datetime(2026, 8, 7, 12, 0, tzinfo=PRAGUE)
        )


class TestDstArithmeticIsAbsolute:
    """minutes_to() must count real minutes across a DST switch."""

    def test_spring_forward_hour_is_skipped(self):
        day = date(2026, 3, 29)  # 02:00 -> 03:00
        days = {day: _complement_day([("04:00", "05:00")])}
        data = _data(datetime(2026, 3, 29, 0, 0, tzinfo=PRAGUE), days)
        now = datetime(2026, 3, 29, 1, 0, tzinfo=PRAGUE)
        # Wall clock says 180 minutes; real elapsed time is 120.
        assert data.minutes_to("NT", now) == 120

    def test_fall_back_hour_is_counted(self):
        day = date(2026, 10, 25)  # 03:00 -> 02:00
        days = {day: _complement_day([("04:00", "05:00")])}
        data = _data(datetime(2026, 10, 25, 0, 0, tzinfo=PRAGUE), days)
        now = datetime(2026, 10, 25, 1, 0, tzinfo=PRAGUE)
        # Wall clock says 180 minutes; the repeated hour makes it 240.
        assert data.minutes_to("NT", now) == 240


class TestTimelineGaps:
    def test_a_missing_tomorrow_does_not_break_covers(self):
        days = {date(2026, 8, 7): _complement_day([("00:00", "06:00")])}
        data = _data(datetime(2026, 8, 7, 8, 0, tzinfo=PRAGUE), days)
        assert data.covers(datetime(2026, 8, 7, 23, 59, tzinfo=PRAGUE))
        assert not data.covers(datetime(2026, 8, 8, 0, 1, tzinfo=PRAGUE))

    def test_next_boundary_is_none_at_the_very_end(self):
        days = {date(2026, 8, 7): _complement_day([("00:00", "06:00")])}
        data = _data(datetime(2026, 8, 7, 8, 0, tzinfo=PRAGUE), days)
        end = datetime(2026, 8, 8, 0, 0, tzinfo=PRAGUE) + timedelta(minutes=1)
        assert data.next_boundary(end) is None
