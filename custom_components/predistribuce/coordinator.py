"""Data update coordinator for PRE Distribuce HDO.

Scheduling model
----------------
The HDO schedule is published for whole days, so polling frequently buys
nothing. Three independent clocks are used instead:

network refresh
    :class:`~homeassistant.helpers.update_coordinator.DataUpdateCoordinator`
    polling at the configured interval (default 3 h), plus one targeted
    refresh shortly after local midnight so the day rollover always has fresh
    data. On failure the poll backs off (2, 5, 15, 30, 60 min) while the
    cached schedule keeps being served.

boundary tick
    A one-shot timer at the exact NT/VT switching instant, so entities flip
    on time instead of at the next poll.

local tick
    A 60 s timer recomputing time-derived values (minutes to NT/VT, the
    position of the "now" marker). Touches no network.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_time_interval,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_POVEL,
    CONF_UPDATE_INTERVAL,
    DAILY_REFRESH_AT,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    ISSUE_PARSE_FAILED,
    ISSUE_TRACKER_URL,
    LOCAL_TICK_SECONDS,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
    NT,
    PARSE_FAILURES_BEFORE_ISSUE,
    RETRY_BACKOFF_MINUTES,
    TOMORROW_REQUIRED_AFTER_HOUR,
    VT,
)
from .pre_api import (
    PreApiError,
    PreHdoApi,
    PreParseError,
    build_local_html,
    parse_schedules,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TimelineInterval:
    """One tariff interval with absolute (UTC) boundaries.

    Boundaries are stored in UTC on purpose. Python performs *wall-clock*
    arithmetic between two aware datetimes that share the same ``tzinfo``
    object, which silently produces an hour-long error on DST switch days.
    Keeping the timeline in UTC makes every subtraction and comparison
    absolute; values are converted back to local time only for display.
    """

    start: datetime
    end: datetime
    tariff: str


def _local_dt(day: date, hhmm: str) -> datetime:
    """Convert a local wall-clock ``HH:MM`` on ``day`` into an absolute UTC datetime.

    DST-safe: the wall-clock reading is attached to the local zone and only
    then normalised to UTC, so a 23-hour or 25-hour day neither shifts nor
    stretches the schedule. ``24:00`` means midnight of the following day.
    """
    hours, mins = (int(part) for part in hhmm.split(":"))
    if not (0 <= mins < 60 and 0 <= hours <= 24):
        raise ValueError(f"Time out of range: {hhmm!r}")
    tzinfo = dt_util.get_default_time_zone()
    if hours >= 24:
        local = datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=tzinfo)
    else:
        local = datetime.combine(day, time(hours, mins), tzinfo=tzinfo)
    return dt_util.as_utc(local)


def _build_timeline(days: dict[date, list[dict]]) -> list[TimelineInterval]:
    """Flatten per-day schedules into one sorted, absolute timeline."""
    timeline: list[TimelineInterval] = []
    for day, schedule in days.items():
        for item in schedule:
            try:
                start = _local_dt(day, str(item["start"]))
                end = _local_dt(day, str(item["end"]))
            except (KeyError, TypeError, ValueError):
                continue
            if end <= start:
                continue
            timeline.append(
                TimelineInterval(
                    start=start, end=end, tariff=NT if item.get("tariff") == NT else VT
                )
            )
    timeline.sort(key=lambda interval: interval.start)
    return timeline


@dataclass
class HdoData:
    """Parsed HDO data for one metering point.

    ``days`` is keyed by calendar date, so "today" and "tomorrow" are resolved
    at read time. A midnight rollover therefore presents correct data even
    before the next network refresh.
    """

    fetched_at: datetime
    days: dict[date, list[dict]]
    timeline: list[TimelineInterval] = field(default_factory=list)
    strategy: str = "table"
    stale: bool = False

    def schedule_for(self, day: date) -> list[dict]:
        return self.days.get(day, [])

    def covers(self, now: datetime) -> bool:
        """Return True while the timeline still contains ``now``."""
        return bool(self.timeline) and (
            self.timeline[0].start <= now < self.timeline[-1].end
        )

    def has_day(self, day: date) -> bool:
        return bool(self.days.get(day))

    def interval_at(self, now: datetime) -> TimelineInterval | None:
        for interval in self.timeline:
            if interval.start <= now < interval.end:
                return interval
        return None

    def current_tariff(self, now: datetime) -> str | None:
        interval = self.interval_at(now)
        return interval.tariff if interval else None

    def _next_start_utc(self, tariff: str, now: datetime) -> datetime | None:
        for interval in self.timeline:
            if interval.start > now and interval.tariff == tariff:
                return interval.start
        return None

    def next_start(self, tariff: str, now: datetime) -> datetime | None:
        """Start of the next interval of ``tariff`` strictly after ``now``.

        Returned in local time, which is what dashboards and templates expect.
        """
        nxt = self._next_start_utc(tariff, now)
        return dt_util.as_local(nxt) if nxt else None

    def minutes_to(self, tariff: str, now: datetime) -> int | None:
        """Minutes until ``tariff`` becomes active; 0 when active now.

        Computed against the UTC timeline so DST switches do not skew it.
        """
        if self.current_tariff(now) == tariff:
            return 0
        nxt = self._next_start_utc(tariff, now)
        if nxt is None:
            return None
        return int((nxt - dt_util.as_utc(now)).total_seconds() // 60)

    def next_boundary(self, now: datetime) -> datetime | None:
        """The nearest instant at which the tariff can change."""
        for interval in self.timeline:
            if interval.start > now:
                return interval.start
            if interval.end > now:
                return interval.end
        return None


class PreHdoCoordinator(DataUpdateCoordinator[HdoData]):
    """Coordinator downloading the HDO schedule for one command (povel)."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: PreHdoApi) -> None:
        self.povel: str = str(entry.data[CONF_POVEL])
        self._base_interval = timedelta(minutes=_read_interval(entry))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {self.povel}",
            update_interval=self._base_interval,
        )
        self.api = api
        self.last_error: str | None = None
        self._last_error_kind: str | None = None
        self._failures = 0
        self._parse_failures = 0
        self._unsub_boundary: CALLBACK_TYPE | None = None
        self._unsub_local: CALLBACK_TYPE | None = None
        self._unsub_daily: CALLBACK_TYPE | None = None

    # ── lifecycle ──────────────────────────────────────────────────────────

    @callback
    def async_start_timers(self) -> None:
        """Start the local recompute tick and the daily refresh."""
        if self._unsub_local is None:
            self._unsub_local = async_track_time_interval(
                self.hass,
                self._handle_local_tick,
                timedelta(seconds=LOCAL_TICK_SECONDS),
                name=f"{DOMAIN}-{self.povel}-tick",
                cancel_on_shutdown=True,
            )
        self._schedule_daily_refresh()

    async def async_shutdown(self) -> None:
        """Cancel every timer on unload."""
        for attr in ("_unsub_boundary", "_unsub_local", "_unsub_daily"):
            if (unsub := getattr(self, attr)) is not None:
                unsub()
                setattr(self, attr, None)
        await super().async_shutdown()

    # ── timers ─────────────────────────────────────────────────────────────

    @callback
    def _schedule_daily_refresh(self) -> None:
        """Schedule a network refresh shortly after the next local midnight."""
        if self._unsub_daily is not None:
            self._unsub_daily()
        now = dt_util.now()
        target = datetime.combine(
            now.date() + timedelta(days=1),
            DAILY_REFRESH_AT,
            tzinfo=dt_util.get_default_time_zone(),
        )
        self._unsub_daily = async_track_point_in_time(
            self.hass, self._handle_daily_refresh, target
        )

    @callback
    def _handle_daily_refresh(self, _now: datetime) -> None:
        self._unsub_daily = None
        self._schedule_daily_refresh()
        self.config_entry.async_create_task(
            self.hass, self.async_request_refresh(), eager_start=False
        )

    @callback
    def _schedule_boundary(self, data: HdoData) -> None:
        """Fire exactly when the tariff switches, not at the next poll."""
        if self._unsub_boundary is not None:
            self._unsub_boundary()
            self._unsub_boundary = None
        boundary = data.next_boundary(dt_util.now())
        if boundary is None:
            return
        self._unsub_boundary = async_track_point_in_time(
            self.hass, self._handle_boundary, boundary + timedelta(seconds=2)
        )

    @callback
    def _handle_boundary(self, _now: datetime) -> None:
        self._unsub_boundary = None
        self.async_update_listeners()
        if not self.data:
            return
        if self.data.next_boundary(dt_util.now()) is None:
            # The timeline just ran out (PRE never published tomorrow), so the
            # entities would sit unavailable until the next scheduled poll.
            # Refresh right away instead of waiting.
            self.config_entry.async_create_task(
                self.hass, self.async_request_refresh(), eager_start=False
            )
            return
        self._schedule_boundary(self.data)

    @callback
    def _handle_local_tick(self, _now: datetime) -> None:
        """Recompute time-derived values without touching the network."""
        if self.data is None:
            return
        self.async_update_listeners()

    # ── data ───────────────────────────────────────────────────────────────

    def _needs_fetch(self, now: datetime) -> bool:
        """Decide whether a network request is actually necessary.

        The schedule is valid for whole days, so a poll is skipped while the
        cache still covers today *and* tomorrow and was not fetched before the
        current day started.
        """
        data = self.data
        if data is None or data.stale:
            return True
        today = now.date()
        if data.fetched_at.date() != today:
            return True
        if not data.has_day(today):
            return True
        # PRE does not always publish tomorrow early in the day. Demanding it
        # unconditionally would make every poll hit the network, defeating the
        # whole point of the cache, so it is only required late in the day.
        if now.hour >= TOMORROW_REQUIRED_AFTER_HOUR and not data.has_day(
            today + timedelta(days=1)
        ):
            return True
        return not data.covers(now)

    async def _async_update_data(self) -> HdoData:
        now = dt_util.now()
        today = now.date()
        tomorrow = today + timedelta(days=1)

        if not self._needs_fetch(now):
            _LOGGER.debug(
                "Schedule for povel %s still valid, skipping the request",
                self.povel,
            )
            assert self.data is not None
            self._schedule_boundary(self.data)
            return self.data

        try:
            html = await self.api.async_fetch_schedule_page(self.povel, today, tomorrow)
            (
                schedule_today,
                schedule_tomorrow,
                strategy,
            ) = await self.hass.async_add_executor_job(
                parse_schedules, html, today, tomorrow
            )
        except PreApiError as err:
            return self._handle_failure(err, now)

        self._failures = 0
        self._parse_failures = 0
        self.last_error = None
        self._last_error_kind = None
        self._clear_parse_issue()

        days: dict[date, list[dict]] = {today: schedule_today}
        if schedule_tomorrow:
            days[tomorrow] = schedule_tomorrow

        data = HdoData(
            fetched_at=now,
            days=days,
            timeline=_build_timeline(days),
            strategy=strategy,
        )
        self.update_interval = self._base_interval
        self._schedule_boundary(data)
        return data

    def _handle_failure(self, err: PreApiError, now: datetime) -> HdoData:
        """Serve the cache during an outage, or fail the update."""
        self._failures += 1
        self._last_error_kind = type(err).__name__
        # Bounded: the message can embed text from the remote page.
        self.last_error = f"{self._last_error_kind}: {err}"[:300]

        if isinstance(err, PreParseError):
            self._parse_failures += 1
            if self._parse_failures >= PARSE_FAILURES_BEFORE_ISSUE:
                self._raise_parse_issue()

        # Back off so a PRE outage is not hammered at the normal cadence.
        index = min(self._failures - 1, len(RETRY_BACKOFF_MINUTES) - 1)
        backoff = timedelta(minutes=RETRY_BACKOFF_MINUTES[index])
        self.update_interval = min(self._base_interval, backoff)

        data = self.data
        if data is not None and data.covers(now):
            _LOGGER.warning(
                "PRE fetch failed for povel %s (attempt %s), serving the cached"
                " schedule: %s",
                self.povel,
                self._failures,
                err,
            )
            data.stale = True
            self._schedule_boundary(data)
            return data

        raise UpdateFailed(f"Cannot load HDO data: {err}") from err

    # ── repair issues ──────────────────────────────────────────────────────

    def _raise_parse_issue(self) -> None:
        """Tell the user the PRE page layout changed, in the Repairs panel."""
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{ISSUE_PARSE_FAILED}_{self.povel}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_PARSE_FAILED,
            # Only our own error class name is passed through: the issue text
            # is rendered as markdown, so remote page content must not reach it.
            translation_placeholders={
                "povel": self.povel,
                "error": self._last_error_kind or "PreParseError",
                "issue_url": ISSUE_TRACKER_URL,
            },
        )

    def _clear_parse_issue(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, f"{ISSUE_PARSE_FAILED}_{self.povel}")

    # ── presentation helpers ───────────────────────────────────────────────

    def render_html(self, now: datetime) -> str:
        """Build the dashboard bar for the current day."""
        data = self.data
        if data is None:
            return ""
        return build_local_html(
            data.schedule_for(now.date()),
            now.strftime("%d.%m.%Y"),
            now.hour * 60 + now.minute,
        )


def _read_interval(entry: ConfigEntry) -> int:
    """Read and clamp the configured polling interval (minutes)."""
    try:
        value = int(entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL))
    except (TypeError, ValueError):
        return DEFAULT_UPDATE_INTERVAL
    return max(MIN_UPDATE_INTERVAL, min(MAX_UPDATE_INTERVAL, value))
