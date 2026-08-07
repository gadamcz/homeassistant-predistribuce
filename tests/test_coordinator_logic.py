"""Tests of the pure time logic in the coordinator.

These exercise the parts that used to be wrong: DST-day arithmetic, the
midnight rollover and the "is a network request actually needed" decision.
No Home Assistant instance is started; only helpers are used.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from custom_components.predistribuce.coordinator import (
    HdoData,
    _build_timeline,
    _local_dt,
)

PRAGUE = ZoneInfo("Europe/Prague")


@pytest.fixture(autouse=True)
def _prague(monkeypatch):
    """Pin the "local" timezone used by the helpers to Europe/Prague."""
    from homeassistant.util import dt as dt_util

    monkeypatch.setattr(dt_util, "get_default_time_zone", lambda: PRAGUE)


def _day(nt_windows):
    """Build a gapless day from NT windows for the tests."""
    from custom_components.predistribuce.pre_api import _complement_day

    return _complement_day(nt_windows)


class TestLocalDt:
    def test_plain_day(self):
        assert _local_dt(date(2026, 8, 7), "06:30") == datetime(
            2026, 8, 7, 6, 30, tzinfo=PRAGUE
        )
        # Stored in UTC so arithmetic stays absolute.
        assert _local_dt(date(2026, 8, 7), "06:30").tzinfo is UTC

    def test_midnight_end_rolls_to_next_day(self):
        assert _local_dt(date(2026, 8, 7), "24:00") == datetime(
            2026, 8, 8, 0, 0, tzinfo=PRAGUE
        )

    def test_rejects_nonsense(self):
        with pytest.raises(ValueError):
            _local_dt(date(2026, 8, 7), "25:00")

    def test_dst_spring_forward_day_is_23_hours(self):
        """29. 3. 2026 has 23 hours; wall-clock times must not shift."""
        day = date(2026, 3, 29)
        start = _local_dt(day, "00:00")
        end = _local_dt(day, "24:00")
        assert (end - start) == timedelta(hours=23)
        # A time after the switch keeps its wall-clock reading locally.
        assert _local_dt(day, "10:00").astimezone(PRAGUE).hour == 10

    def test_dst_fall_back_day_is_25_hours(self):
        day = date(2026, 10, 25)
        start = _local_dt(day, "00:00")
        end = _local_dt(day, "24:00")
        assert (end - start) == timedelta(hours=25)
        assert _local_dt(day, "10:00").astimezone(PRAGUE).hour == 10


class TestTimeline:
    def test_spans_two_days_sorted(self):
        today, tomorrow = date(2026, 8, 7), date(2026, 8, 8)
        timeline = _build_timeline(
            {today: _day([("00:00", "06:00")]), tomorrow: _day([("01:00", "02:00")])}
        )
        assert timeline == sorted(timeline, key=lambda i: i.start)
        assert timeline[0].start == datetime(2026, 8, 7, 0, 0, tzinfo=PRAGUE)
        assert timeline[-1].end == datetime(2026, 8, 9, 0, 0, tzinfo=PRAGUE)
        assert all(i.start.tzinfo is UTC for i in timeline)

    def test_is_contiguous_across_midnight(self):
        today, tomorrow = date(2026, 8, 7), date(2026, 8, 8)
        timeline = _build_timeline(
            {today: _day([("22:00", "24:00")]), tomorrow: _day([("00:00", "02:00")])}
        )
        for previous, following in pairwise(timeline):
            assert previous.end == following.start

    def test_drops_malformed_entries(self):
        timeline = _build_timeline(
            {date(2026, 8, 7): [{"start": "bad", "end": "02:00", "tariff": "NT"}]}
        )
        assert timeline == []


def _data(fetched_at: datetime, days: dict) -> HdoData:
    return HdoData(fetched_at=fetched_at, days=days, timeline=_build_timeline(days))


class TestHdoData:
    def setup_method(self):
        self.today = date(2026, 8, 7)
        self.tomorrow = date(2026, 8, 8)
        self.days = {
            self.today: _day([("00:00", "02:00"), ("14:40", "18:40")]),
            self.tomorrow: _day([("01:00", "03:00")]),
        }
        self.data = _data(datetime(2026, 8, 7, 8, 0, tzinfo=PRAGUE), self.days)

    def test_current_tariff(self):
        night = datetime(2026, 8, 7, 1, 0, tzinfo=PRAGUE)
        noon = datetime(2026, 8, 7, 12, 0, tzinfo=PRAGUE)
        assert self.data.current_tariff(night) == "NT"
        assert self.data.current_tariff(noon) == "VT"

    def test_minutes_to_is_zero_when_active(self):
        now = datetime(2026, 8, 7, 15, 0, tzinfo=PRAGUE)
        assert self.data.minutes_to("NT", now) == 0
        assert self.data.minutes_to("VT", now) == 220  # until 18:40

    def test_minutes_to_crosses_midnight(self):
        now = datetime(2026, 8, 7, 23, 0, tzinfo=PRAGUE)
        # Next NT starts tomorrow 01:00 → 120 minutes.
        assert self.data.minutes_to("NT", now) == 120

    def test_next_start_is_strictly_in_the_future(self):
        boundary = datetime(2026, 8, 7, 14, 40, tzinfo=PRAGUE)
        assert self.data.next_start("NT", boundary) == datetime(
            2026, 8, 8, 1, 0, tzinfo=PRAGUE
        )

    def test_next_boundary(self):
        now = datetime(2026, 8, 7, 12, 0, tzinfo=PRAGUE)
        assert self.data.next_boundary(now) == datetime(
            2026, 8, 7, 14, 40, tzinfo=PRAGUE
        )

    def test_covers(self):
        assert self.data.covers(datetime(2026, 8, 7, 12, 0, tzinfo=PRAGUE))
        assert not self.data.covers(datetime(2026, 8, 9, 0, 1, tzinfo=PRAGUE))
        assert not self.data.covers(datetime(2026, 8, 6, 23, 0, tzinfo=PRAGUE))

    def test_rollover_presents_tomorrow_as_today(self):
        """After midnight the data must present the correct day without a fetch."""
        after_midnight = datetime(2026, 8, 8, 0, 30, tzinfo=PRAGUE)
        assert self.data.schedule_for(after_midnight.date()) == self.days[self.tomorrow]
        assert self.data.current_tariff(after_midnight) == "VT"
        assert self.data.minutes_to("NT", after_midnight) == 30

    def test_unknown_day_returns_empty(self):
        assert self.data.schedule_for(date(2030, 1, 1)) == []

    def test_minutes_to_returns_none_beyond_the_timeline(self):
        # No NT is scheduled after tomorrow 03:00 in this fixture.
        now = datetime(2026, 8, 8, 4, 0, tzinfo=PRAGUE)
        assert self.data.minutes_to("NT", now) is None
