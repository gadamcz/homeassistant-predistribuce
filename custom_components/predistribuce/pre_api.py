"""Async client and parsers for the PRE Distribuce HDO web page.

Parsing is defensive: the page layout is not an API, so every step
validates its input and raises PreParseError instead of crashing.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime

import aiohttp
from bs4 import BeautifulSoup

from .const import BASE_URL, NT, POVEL_RE, VT

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
MAX_RESPONSE_BYTES = 3_000_000  # safety cap, the page is ~200 kB

# PRE serves a different page variant to non-browser clients at times;
# use ordinary browser headers to always get the full markup.
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "cs,en;q=0.8",
}


class PreApiError(Exception):
    """Base error while talking to predistribuce.cz."""


class PreConnectionError(PreApiError):
    """Network-level failure."""


class PreParseError(PreApiError):
    """The page did not contain the expected data."""


class InvalidPovel(PreApiError):
    """The HDO command id has an invalid format."""


def validate_povel(povel: str) -> str:
    """Validate and normalize an HDO command id (defense against URL injection)."""
    povel = str(povel).strip()
    if not POVEL_RE.match(povel):
        raise InvalidPovel(f"Invalid HDO command id: {povel!r}")
    return povel


class PreHdoApi:
    """Thin async client for the PRE 'stav HDO' page."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def _get(self, params: dict | None = None) -> str:
        try:
            async with self._session.get(
                BASE_URL,
                params=params,
                timeout=REQUEST_TIMEOUT,
                headers=REQUEST_HEADERS,
            ) as resp:
                if resp.status != 200:
                    raise PreConnectionError(f"HTTP {resp.status} from PRE")
                if (
                    resp.content_length is not None
                    and resp.content_length > MAX_RESPONSE_BYTES
                ):
                    raise PreConnectionError("Response from PRE too large")
                body = await resp.read()
                if len(body) > MAX_RESPONSE_BYTES:
                    raise PreConnectionError("Response from PRE too large")
                return body.decode(resp.charset or "utf-8", errors="replace")
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise PreConnectionError(f"Error fetching PRE page: {err}") from err

    async def async_fetch_schedule_page(
        self, povel: str, day_from: date, day_to: date
    ) -> str:
        """Download the schedule page for a command and a date range."""
        povel = validate_povel(povel)
        params = {
            "povel": povel,
            "den_od": day_from.day,
            "mesic_od": day_from.month,
            "rok_od": day_from.year,
            "den_do": day_to.day,
            "mesic_do": day_to.month,
            "rok_do": day_to.year,
        }
        return await self._get(params)

    async def async_fetch_default_page(self) -> str:
        """Download the page without parameters (used to list commands)."""
        return await self._get()


# ── Parsers (sync, run in executor) ─────────────────────────────────────────


def parse_povel_options(html: str) -> list[tuple[str, str]]:
    """Parse the <select> with available HDO commands.

    Returns a list of (value, label). Empty list when not found - the
    config flow then falls back to manual input.
    """
    soup = BeautifulSoup(html, "html.parser")
    select = soup.find("select", attrs={"name": "povel"}) or soup.find(
        "select", id="povel"
    )
    options: list[tuple[str, str]] = []
    if select is None:
        return options
    for opt in select.find_all("option"):
        value = (opt.get("value") or "").strip()
        label = " ".join(opt.get_text(" ", strip=True).split())
        if value and POVEL_RE.match(value):
            options.append((value, label or value))
    return options


_DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.?$")
_TIME_RANGE_RE = re.compile(r"(\d{1,2}:\d{2})\s*[-–]\s*(\d{1,2}:\d{2})")


def _minutes(value: str) -> int:
    h, m = value.split(":")
    return int(h) * 60 + int(m)


def _complement_day(nt_ranges: list[tuple[str, str]]) -> list[dict]:
    """Build the full-day NT/VT alternation from NT ranges."""
    result: list[dict] = []
    cursor = "00:00"
    for start, end in nt_ranges:
        if _minutes(start) > _minutes(cursor):
            result.append({"start": cursor, "end": start, "tariff": VT})
        result.append({"start": start, "end": end, "tariff": NT})
        cursor = end
    if _minutes(cursor) < 1440:
        result.append({"start": cursor, "end": "24:00", "tariff": VT})
    return result


def _parse_day_table(soup) -> dict[tuple[int, int], list[dict]]:
    """Parse the 'Casy spinani' table: date -> full-day schedule.

    The table lists the active (NT / appliance-on) ranges per day and
    carries explicit dates, which makes it far more robust than the
    visual bar markup.
    """
    days: dict[tuple[int, int], list[dict]] = {}
    for row in soup.find_all("tr"):
        cells = row.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        match = _DATE_RE.match(cells[0].get_text(strip=True))
        if not match:
            continue
        ranges = _TIME_RANGE_RE.findall(cells[1].get_text(" ", strip=True))
        if not ranges:
            continue
        nt_ranges = sorted(ranges, key=lambda r: _minutes(r[0]))
        days[(int(match.group(1)), int(match.group(2)))] = _complement_day(nt_ranges)
    return days


def parse_schedules(
    html: str, today: date, tomorrow: date
) -> tuple[list[dict], list[dict]]:
    """Parse the schedule page into (today, tomorrow) interval lists.

    The source is the per-day "switching times" table, which carries
    explicit dates and is independent of the visual bar markup.
    """
    soup = BeautifulSoup(html, "html.parser")

    days = _parse_day_table(soup)
    day_today = days.get((today.day, today.month))
    day_tomorrow = days.get((tomorrow.day, tomorrow.month), [])
    if not day_today:
        title = soup.title.get_text(strip=True) if soup.title else "?"
        raise PreParseError(
            "No HDO schedule table found on the page"
            f" (title={title!r}, tr_rows={len(soup.find_all('tr'))},"
            f" html_bytes={len(html)}, days_found={sorted(days)})"
        )
    return day_today, day_tomorrow


# ── Local HTML rendering (security: no remote HTML/scripts pass through) ────

_HTML_STYLES = """
<style>
  .pre-hdo { font-family: inherit; }
  .pre-hdo .bar { position: relative; height: 30px; border-radius: 4px;
                  overflow: hidden; background: rgba(128,128,128,.25); }
  .pre-hdo .seg { position: absolute; top: 0; height: 100%; }
  .pre-hdo .nt { background: #242F65; }
  .pre-hdo .vt { background: #9CACC5; }
  .pre-hdo .mark { position: absolute; top: 0; bottom: 0; width: 0;
                   border-left: 2px solid #e53935; z-index: 2; }
  .pre-hdo .row { display: flex; justify-content: space-between;
                  font-size: 13px; margin: 6px 0; }
  .pre-hdo .legend i { display: inline-block; width: 12px; height: 12px;
                       border-radius: 2px; margin: 0 5px 0 12px;
                       vertical-align: -1px; }
</style>
"""


def _to_min(value: str) -> int:
    h, m = value.split(":")
    return int(h) * 60 + int(m)


def build_local_html(schedule_today: list[dict], now: datetime) -> str:
    """Build the schedule-bar HTML locally from parsed data.

    No remote HTML or scripts are passed through to dashboards.
    """
    segs = []
    nt_total = 0
    for item in schedule_today:
        try:
            start = _to_min(item["start"])
            end = 1440 if item["end"] == "24:00" else _to_min(item["end"])
        except (KeyError, ValueError):
            continue
        if end <= start:
            continue
        tariff = item.get("tariff", VT)
        if tariff == NT:
            nt_total += end - start
        css = "nt" if tariff == NT else "vt"
        segs.append(
            f'<div class="seg {css}" style="left:{start / 14.4:.2f}%;'
            f'width:{(end - start) / 14.4:.2f}%" '
            f'title="{item["start"]} - {item["end"]} {tariff}"></div>'
        )
    now_pct = (now.hour * 60 + now.minute) / 14.4
    hours, minutes = divmod(nt_total, 60)
    total = f"{hours} h {minutes} min" if minutes else f"{hours} h"
    return (
        _HTML_STYLES
        + '<div class="pre-hdo">'
        + f'<div class="row"><b>{now.strftime("%d.%m.%Y")}</b>'
        + f"<span>NT celkem: {total}</span></div>"
        + f'<div class="bar">{"".join(segs)}'
        + f'<div class="mark" style="left:{now_pct:.2f}%"></div></div>'
        + '<div class="row legend"><span></span><span>'
        + '<i class="seg nt"></i>NT<i class="seg vt"></i>VT</span></div>'
        + "</div>"
    )
