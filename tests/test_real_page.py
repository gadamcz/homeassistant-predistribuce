"""Regression test against a real capture of the PRE page.

The expected schedule is the one a live Home Assistant instance reported for
command 501 on 2026-08-07, so this pins the parser to reality rather than to
an assumption about the markup.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from custom_components.predistribuce.pre_api import parse_schedules

FIXTURE = Path(__file__).parent / "fixtures" / "stav_hdo_501.html"
TODAY = date(2026, 8, 7)
TOMORROW = date(2026, 8, 8)

# Exactly what binary_sensor.hdo_501 exposed as schedule_today.
EXPECTED = [
    {"start": "00:00", "end": "02:00", "tariff": "NT"},
    {"start": "02:00", "end": "02:40", "tariff": "VT"},
    {"start": "02:40", "end": "06:40", "tariff": "NT"},
    {"start": "06:40", "end": "07:20", "tariff": "VT"},
    {"start": "07:20", "end": "11:00", "tariff": "NT"},
    {"start": "11:00", "end": "11:40", "tariff": "VT"},
    {"start": "11:40", "end": "14:00", "tariff": "NT"},
    {"start": "14:00", "end": "14:40", "tariff": "VT"},
    {"start": "14:40", "end": "18:40", "tariff": "NT"},
    {"start": "18:40", "end": "19:20", "tariff": "VT"},
    {"start": "19:20", "end": "22:20", "tariff": "NT"},
    {"start": "22:20", "end": "23:00", "tariff": "VT"},
    {"start": "23:00", "end": "24:00", "tariff": "NT"},
]


def test_matches_the_live_instance():
    html = FIXTURE.read_text(encoding="utf-8")
    today, tomorrow, strategy = parse_schedules(html, TODAY, TOMORROW)
    assert strategy == "table"
    assert today == EXPECTED
    assert tomorrow == EXPECTED


def test_nt_total_is_20_hours():
    """The live instance reported "NT celkem: 20 h" for this day."""
    html = FIXTURE.read_text(encoding="utf-8")
    today, _, _ = parse_schedules(html, TODAY, TOMORROW)

    def minutes(value: str) -> int:
        hours, mins = value.split(":")
        return int(hours) * 60 + int(mins)

    total = sum(
        minutes(item["end"]) - minutes(item["start"])
        for item in today
        if item["tariff"] == "NT"
    )
    assert total == 20 * 60
