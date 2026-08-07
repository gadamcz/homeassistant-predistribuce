"""Async client and HTML parsers for the PRE Distribuce "stav HDO" page.

The upstream page is a rendered website, not an API. Every parsing step is
therefore defensive: it validates its input, never trusts remote markup and
raises :class:`PreParseError` with a diagnostic message instead of crashing.

Two independent parsing strategies are implemented:

``_parse_day_table``
    Primary. Reads the per-day "Časy spínání" table, which carries explicit
    dates and is far more stable than the visual layout.
``_parse_bar_markup``
    Fallback. Reads the graphical day bar (``#component-hdo-dnes``) used by
    the original v1 integration. Only covers the currently displayed day.

If PRE reorganises the page, the fallback usually keeps the integration
alive for "today" while the primary strategy is fixed.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from html import escape
from typing import Any
from urllib.parse import urljoin, urlsplit

import aiohttp
from bs4 import BeautifulSoup

from .const import ALLOWED_HOSTS, BASE_URL, NT, POVEL_RE, VT

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10)

# Safety cap; the real page is ~200 kB. Protects against a hostile or broken
# upstream streaming an unbounded body into memory.
MAX_RESPONSE_BYTES = 3_000_000

MAX_REDIRECTS = 3

# PRE occasionally serves a reduced page variant to non-browser clients;
# ordinary browser headers reliably return the full markup.
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "cs,en;q=0.8",
}


def _decode(body: bytes, charset: str | None) -> str:
    """Decode a response body, tolerating a bogus charset from the server."""
    for encoding in (charset, "utf-8"):
        if not encoding:
            continue
        try:
            return body.decode(encoding, errors="replace")
        except LookupError:
            _LOGGER.debug("Unknown charset %r from PRE, falling back", encoding)
    return body.decode("utf-8", errors="replace")


class PreApiError(Exception):
    """Base error while talking to predistribuce.cz."""


class PreConnectionError(PreApiError):
    """Network-level failure (DNS, TLS, timeout, HTTP status, redirect)."""


class PreParseError(PreApiError):
    """The page did not contain the expected data."""


class InvalidPovel(PreApiError):
    """The HDO command id has an invalid format."""


def validate_povel(povel: Any) -> str:
    """Validate and normalise an HDO command id.

    This is the single choke point protecting the outgoing request against
    query-string injection; everything downstream may assume the value is a
    short alphanumeric token.
    """
    text = str(povel).strip()
    if not POVEL_RE.match(text):
        raise InvalidPovel(f"Invalid HDO command id: {text[:32]!r}")
    return text


class PreHdoApi:
    """Thin async client for the PRE "stav HDO" page."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def _get(self, params: dict[str, Any] | None = None) -> str:
        """Fetch the page, enforcing host, size and content-type limits.

        Redirects are followed manually rather than by aiohttp, for two
        reasons: an unexpected host must never even receive the request, and
        aiohttp merely *appends* ``params`` to whatever query the redirect
        target carries. A ``Location`` of ``?povel=999`` would therefore be
        sent as ``povel=999&povel=501`` and the server would answer for a
        different metering point — a silent data error, not a failure.
        """
        url = BASE_URL
        try:
            for _ in range(MAX_REDIRECTS + 1):
                self._assert_allowed(url)
                async with self._session.get(
                    url,
                    params=params,
                    timeout=REQUEST_TIMEOUT,
                    headers=REQUEST_HEADERS,
                    allow_redirects=False,
                ) as resp:
                    if resp.status in (301, 302, 303, 307, 308):
                        location = resp.headers.get("Location")
                        if not location:
                            raise PreConnectionError(
                                f"HTTP {resp.status} from PRE without Location"
                            )
                        # urljoin keeps relative redirects working. The
                        # target's own query is dropped: ``params`` is the
                        # authoritative one and aiohttp would append, not
                        # replace. A malformed Location raises ValueError.
                        try:
                            url = urljoin(str(resp.url), location).split("?", 1)[0]
                        except ValueError as err:
                            raise PreConnectionError(
                                f"Malformed Location header from PRE: {err}"
                            ) from err
                        continue

                    if resp.status != 200:
                        raise PreConnectionError(f"HTTP {resp.status} from PRE")

                    content_type = (resp.content_type or "").lower()
                    if content_type and not content_type.startswith(
                        ("text/html", "application/xhtml")
                    ):
                        raise PreConnectionError(
                            f"Unexpected content type from PRE: {content_type!r}"
                        )

                    declared = resp.content_length
                    if declared is not None and declared > MAX_RESPONSE_BYTES:
                        raise PreConnectionError("Response from PRE too large")

                    return _decode(await self._read_capped(resp), resp.charset)

            raise PreConnectionError("Too many redirects from PRE")
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError) as err:
            raise PreConnectionError(f"Error fetching PRE page: {err}") from err

    @staticmethod
    async def _read_capped(resp: aiohttp.ClientResponse) -> bytes:
        """Read the whole body, but never more than MAX_RESPONSE_BYTES.

        Deliberately iterates over chunks instead of calling
        ``resp.content.read(n)``: that returns as soon as *any* data is
        available, so on a chunked or compressed response it silently
        truncates the page to its first chunk. The PRE page arrives in
        several chunks, and a truncated body parses as "no schedule found".
        """
        chunks: list[bytes] = []
        total = 0
        async for chunk in resp.content.iter_chunked(65536):
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                raise PreConnectionError("Response from PRE too large")
            chunks.append(chunk)
        return b"".join(chunks)

    @staticmethod
    def _assert_allowed(url: str) -> None:
        """Refuse to contact anything but predistribuce.cz over HTTPS."""
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or host not in ALLOWED_HOSTS:
            raise PreConnectionError(f"Refusing to request an unexpected URL: {url!r}")

    async def async_fetch_schedule_page(
        self, povel: str, day_from: date, day_to: date
    ) -> str:
        """Download the schedule page for one command and a date range."""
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
        """Download the bare page (used to enumerate available commands)."""
        return await self._get()


# ── Parsers (synchronous, executed in an executor thread) ───────────────────

_DATE_RE = re.compile(r"^(\d{1,2})\.\s*(\d{1,2})\.?(?:\s*(\d{4}))?$")
_TIME_RANGE_RE = re.compile(r"(\d{1,2}:\d{2})\s*[-–—]\s*(\d{1,2}:\d{2})")
_TIME_RE = re.compile(r"^([01]?\d|2[0-4]):([0-5]\d)$")


def _minutes(value: str) -> int:
    """Convert ``HH:MM`` to minutes since midnight. Raises ValueError."""
    if not _TIME_RE.match(value):
        raise ValueError(f"Not a time: {value!r}")
    hours, mins = value.split(":")
    total = int(hours) * 60 + int(mins)
    if not 0 <= total <= 1440:
        raise ValueError(f"Time out of range: {value!r}")
    return total


def _hhmm(total: int) -> str:
    """Inverse of :func:`_minutes`; 1440 renders as ``24:00``."""
    return f"{total // 60:02d}:{total % 60:02d}" if total < 1440 else "24:00"


def parse_povel_options(html: str) -> list[tuple[str, str]]:
    """Parse the ``<select>`` listing available HDO commands.

    Returns ``(value, label)`` pairs. An empty list is a valid result — the
    config flow then falls back to free-text entry.
    """
    soup = BeautifulSoup(html, "html.parser")
    select = soup.find("select", attrs={"name": "povel"}) or soup.find(
        "select", id="povel"
    )
    options: list[tuple[str, str]] = []
    if select is None:
        return options
    seen: set[str] = set()
    for opt in select.find_all("option"):
        value = (opt.get("value") or "").strip()
        if not value or value in seen or not POVEL_RE.match(value):
            continue
        seen.add(value)
        label = " ".join(opt.get_text(" ", strip=True).split())
        options.append((value, label or value))
    return options


def _complement_day(nt_ranges: list[tuple[str, str]]) -> list[dict[str, str]]:
    """Turn a list of NT windows into a gapless full-day NT/VT alternation.

    Overlapping or unordered inputs are merged; anything not covered by an NT
    window becomes VT. The result always spans ``00:00``–``24:00``.
    """
    windows: list[tuple[int, int]] = []
    for start, end in nt_ranges:
        try:
            begin, finish = _minutes(start), _minutes(end)
        except ValueError:
            continue
        if finish == begin:
            # Degenerate range (e.g. "00:00 - 00:00"): no NT window at all.
            continue
        if finish < begin:
            # A window crossing midnight is clamped to the end of the day;
            # the remainder belongs to the next day's own row.
            finish = 1440
        windows.append((begin, finish))

    windows.sort()
    merged: list[list[int]] = []
    for begin, finish in windows:
        if merged and begin <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], finish)
        else:
            merged.append([begin, finish])

    result: list[dict[str, str]] = []
    cursor = 0
    for begin, finish in merged:
        if begin > cursor:
            result.append({"start": _hhmm(cursor), "end": _hhmm(begin), "tariff": VT})
        result.append({"start": _hhmm(begin), "end": _hhmm(finish), "tariff": NT})
        cursor = finish
    if cursor < 1440:
        result.append({"start": _hhmm(cursor), "end": "24:00", "tariff": VT})
    return result


def _parse_day_table(soup: BeautifulSoup) -> dict[tuple[int, int], list[dict]]:
    """Primary strategy: the per-day "Časy spínání" table.

    Returns a mapping ``(day, month) -> full-day schedule``. The table lists
    the active (NT) windows per day and carries explicit dates, which makes it
    independent of the visual bar markup.
    """
    days: dict[tuple[int, int], list[dict]] = {}
    for row in soup.find_all("tr"):
        cells = row.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        match = _DATE_RE.match(cells[0].get_text(strip=True))
        if not match:
            continue
        text = " ".join(cell.get_text(" ", strip=True) for cell in cells[1:])
        ranges = _TIME_RANGE_RE.findall(text)
        if not ranges:
            continue
        schedule = _complement_day(ranges)
        if schedule:
            days[(int(match.group(1)), int(match.group(2)))] = schedule
    return days


def _parse_bar_markup(soup: BeautifulSoup) -> list[dict[str, str]] | None:
    """Fallback strategy: the graphical day bar ``#component-hdo-dnes``.

    Each segment carries a ``hdont``/``hdovt`` class and a ``title`` with the
    time range. Only the currently displayed day is available this way.
    """
    container = soup.find(id="component-hdo-dnes")
    if container is None:
        return None

    segments: list[tuple[int, int, str]] = []
    for span in container.find_all(["span", "div"]):
        classes = " ".join(span.get("class") or [])
        if "hdont" in classes:
            tariff = NT
        elif "hdovt" in classes:
            tariff = VT
        else:
            continue
        match = _TIME_RANGE_RE.search(span.get("title") or "")
        if not match:
            continue
        try:
            begin, finish = _minutes(match.group(1)), _minutes(match.group(2))
        except ValueError:
            continue
        if finish > begin:
            segments.append((begin, finish, tariff))

    if not segments:
        return None
    # Reuse the NT windows and rebuild the day, so the output is gapless even
    # if the markup skips VT segments.
    nt_ranges = [
        (_hhmm(begin), _hhmm(finish))
        for begin, finish, tariff in segments
        if tariff == NT
    ]
    return _complement_day(nt_ranges)


def parse_schedules(
    html: str, today: date, tomorrow: date
) -> tuple[list[dict], list[dict], str]:
    """Parse the page into ``(today, tomorrow, strategy)``.

    ``strategy`` is ``"table"`` or ``"bar"`` and is surfaced in diagnostics so
    a silent downgrade to the fallback parser is visible.

    Raises :class:`PreParseError` when today's schedule cannot be determined;
    an empty ``tomorrow`` is normal (PRE does not always publish it).
    """
    soup = BeautifulSoup(html, "html.parser")

    days = _parse_day_table(soup)
    day_today = days.get((today.day, today.month))
    day_tomorrow = days.get((tomorrow.day, tomorrow.month), [])
    if day_today:
        return day_today, day_tomorrow, "table"

    fallback = _parse_bar_markup(soup)
    if fallback:
        _LOGGER.debug("Day table not found, using the bar-markup fallback parser")
        return fallback, [], "bar"

    title = (soup.title.get_text(strip=True) if soup.title else "?")[:120]
    raise PreParseError(
        "No HDO schedule found on the page"
        f" (title={title!r}, tr_rows={len(soup.find_all('tr'))},"
        f" html_bytes={len(html)}, days_found={sorted(days)})"
    )


# ── Local HTML rendering ────────────────────────────────────────────────────
#
# Security: the dashboard attribute is built here from already-parsed values,
# never by forwarding remote markup. Everything interpolated is additionally
# HTML-escaped, so even a future parser change cannot inject markup into a
# dashboard that renders ``html_values``.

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


def build_local_html(
    schedule: list[dict], day_label: str, now_minutes: int | None
) -> str:
    """Render the day bar as a self-contained HTML snippet.

    ``now_minutes`` positions the red "now" marker; pass ``None`` to omit it
    (e.g. when rendering tomorrow).
    """
    segments: list[str] = []
    nt_total = 0
    for item in schedule:
        try:
            start = _minutes(str(item["start"]))
            end = _minutes(str(item["end"]))
        except (KeyError, TypeError, ValueError):
            continue
        if end <= start:
            continue
        tariff = NT if item.get("tariff") == NT else VT
        if tariff == NT:
            nt_total += end - start
        segments.append(
            f'<div class="seg {"nt" if tariff == NT else "vt"}"'
            f' style="left:{start / 14.4:.2f}%;width:{(end - start) / 14.4:.2f}%"'
            f' title="{escape(_hhmm(start))} - {escape(_hhmm(end))}'
            f' {escape(tariff)}"></div>'
        )

    hours, mins = divmod(nt_total, 60)
    total = f"{hours} h {mins} min" if mins else f"{hours} h"
    marker = ""
    if now_minutes is not None:
        position = min(max(now_minutes, 0), 1440) / 14.4
        marker = f'<div class="mark" style="left:{position:.2f}%"></div>'
    return (
        _HTML_STYLES
        + '<div class="pre-hdo">'
        + f'<div class="row"><b>{escape(day_label)}</b>'
        + f"<span>NT celkem: {escape(total)}</span></div>"
        + f'<div class="bar">{"".join(segments)}{marker}</div>'
        + '<div class="row legend"><span></span><span>'
        + '<i class="seg nt"></i>NT<i class="seg vt"></i>VT</span></div>'
        + "</div>"
    )
