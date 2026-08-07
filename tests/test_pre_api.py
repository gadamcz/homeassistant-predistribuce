"""Tests of the parsers and the local HTML renderer.

These cover the parts that break when PRE changes their page, plus the
security-relevant escaping and validation.
"""

from __future__ import annotations

from datetime import date

import pytest

from custom_components.predistribuce.pre_api import (
    InvalidPovel,
    PreParseError,
    _complement_day,
    build_local_html,
    parse_povel_options,
    parse_schedules,
    validate_povel,
)

TODAY = date(2026, 8, 7)
TOMORROW = date(2026, 8, 8)

TABLE_PAGE = """
<html><head><title>Stav HDO</title></head><body>
<table>
  <tr><th>Datum</th><th>Časy spínání</th></tr>
  <tr><td>7.8.</td><td>00:00 - 02:00, 02:40 - 06:40, 23:00 - 24:00</td></tr>
  <tr><td>8.8.</td><td>01:00 – 03:00</td></tr>
</table>
</body></html>
"""

BAR_PAGE = """
<html><head><title>Stav HDO</title></head><body>
<div id="component-hdo-dnes">
  <div class="hdo-bar">
    <span class="hdont" title="00:00 - 06:00 NT"></span>
    <span class="hdovt" title="06:00 - 24:00 VT"></span>
  </div>
</div>
</body></html>
"""


class TestValidatePovel:
    @pytest.mark.parametrize("value", ["501", "A1", "abc_123", "0"])
    def test_accepts_valid(self, value):
        assert validate_povel(value) == value

    @pytest.mark.parametrize(
        "value",
        [
            "",
            "   ",
            "501&den_od=1",
            "../../etc/passwd",
            "501 502",
            "x" * 11,
            "50<1>",
            "http://evil.example",
        ],
    )
    def test_rejects_injection(self, value):
        with pytest.raises(InvalidPovel):
            validate_povel(value)

    def test_strips_whitespace(self):
        assert validate_povel("  501\n") == "501"


class TestComplementDay:
    def test_fills_gaps_with_vt(self):
        result = _complement_day([("06:00", "08:00")])
        assert result == [
            {"start": "00:00", "end": "06:00", "tariff": "VT"},
            {"start": "06:00", "end": "08:00", "tariff": "NT"},
            {"start": "08:00", "end": "24:00", "tariff": "VT"},
        ]

    def test_merges_overlaps_and_sorts(self):
        result = _complement_day([("08:00", "10:00"), ("06:00", "09:00")])
        assert result == [
            {"start": "00:00", "end": "06:00", "tariff": "VT"},
            {"start": "06:00", "end": "10:00", "tariff": "NT"},
            {"start": "10:00", "end": "24:00", "tariff": "VT"},
        ]

    def test_full_day_nt(self):
        assert _complement_day([("00:00", "24:00")]) == [
            {"start": "00:00", "end": "24:00", "tariff": "NT"}
        ]

    def test_no_nt_windows(self):
        assert _complement_day([]) == [
            {"start": "00:00", "end": "24:00", "tariff": "VT"}
        ]

    def test_ignores_garbage(self):
        assert _complement_day([("nonsense", "10:00")]) == [
            {"start": "00:00", "end": "24:00", "tariff": "VT"}
        ]

    def test_is_gapless(self):
        result = _complement_day([("02:00", "04:00"), ("10:00", "12:00")])
        cursor = "00:00"
        for item in result:
            assert item["start"] == cursor
            cursor = item["end"]
        assert cursor == "24:00"


class TestParseSchedules:
    def test_table_strategy(self):
        today, tomorrow, strategy = parse_schedules(TABLE_PAGE, TODAY, TOMORROW)
        assert strategy == "table"
        nt_today = [i for i in today if i["tariff"] == "NT"]
        assert nt_today[0] == {"start": "00:00", "end": "02:00", "tariff": "NT"}
        assert [i for i in tomorrow if i["tariff"] == "NT"] == [
            {"start": "01:00", "end": "03:00", "tariff": "NT"}
        ]

    def test_falls_back_to_bar_markup(self):
        today, tomorrow, strategy = parse_schedules(BAR_PAGE, TODAY, TOMORROW)
        assert strategy == "bar"
        assert tomorrow == []
        assert today == [
            {"start": "00:00", "end": "06:00", "tariff": "NT"},
            {"start": "06:00", "end": "24:00", "tariff": "VT"},
        ]

    def test_missing_tomorrow_is_not_an_error(self):
        page = TABLE_PAGE.replace("<tr><td>8.8.</td><td>01:00 – 03:00</td></tr>", "")
        today, tomorrow, _ = parse_schedules(page, TODAY, TOMORROW)
        assert today
        assert tomorrow == []

    def test_raises_with_diagnostics_when_layout_changes(self):
        page = "<html><title>Nope</title><body>x</body></html>"
        with pytest.raises(PreParseError) as excinfo:
            parse_schedules(page, TODAY, TOMORROW)
        assert "Nope" in str(excinfo.value)

    def test_wrong_day_is_not_silently_accepted(self):
        with pytest.raises(PreParseError):
            parse_schedules(TABLE_PAGE, date(2026, 9, 1), date(2026, 9, 2))


class TestParsePovelOptions:
    def test_reads_select(self):
        html = """
        <select name="povel">
          <option value="">-- vyber --</option>
          <option value="501">501 - odblokování NT</option>
          <option value="502">502 - spotřebiče</option>
          <option value="501">501 duplicate</option>
        </select>
        """
        assert parse_povel_options(html) == [
            ("501", "501 - odblokování NT"),
            ("502", "502 - spotřebiče"),
        ]

    def test_missing_select_returns_empty(self):
        assert parse_povel_options("<html></html>") == []

    def test_skips_invalid_values(self):
        html = '<select name="povel"><option value="a b c">x</option></select>'
        assert parse_povel_options(html) == []


class TestBuildLocalHtml:
    def test_renders_segments_and_total(self):
        schedule = [
            {"start": "00:00", "end": "06:00", "tariff": "NT"},
            {"start": "06:00", "end": "24:00", "tariff": "VT"},
        ]
        html = build_local_html(schedule, "07.08.2026", 12 * 60)
        assert 'class="seg nt"' in html
        assert "width:25.00%" in html
        assert "NT celkem: 6 h" in html
        assert "left:50.00%" in html  # the "now" marker at noon

    def test_marker_can_be_omitted(self):
        html = build_local_html([], "zítra", None)
        assert 'class="mark"' not in html

    def test_escapes_hostile_values(self):
        schedule = [
            {"start": '"><script>alert(1)</script>', "end": "06:00", "tariff": "NT"}
        ]
        html = build_local_html(schedule, "<img src=x onerror=1>", 0)
        assert "<script>" not in html
        assert "<img" not in html
        assert "&lt;img" in html

    def test_ignores_malformed_intervals(self):
        schedule = [
            {"start": "10:00", "end": "08:00", "tariff": "NT"},  # end before start
            {"start": "oops", "end": "12:00", "tariff": "NT"},
            {"end": "12:00", "tariff": "NT"},  # missing key
        ]
        html = build_local_html(schedule, "x", None)
        assert '<div class="bar"></div>' in html
        assert "NT celkem: 0 h" in html
