"""Data update coordinator for PRE Distribuce HDO."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_POVEL,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    NT,
    VT,
)
from .pre_api import PreApiError, PreHdoApi, build_local_html, parse_schedules

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class TimelineInterval:
    """One tariff interval with absolute, timezone-aware boundaries."""

    start: datetime
    end: datetime
    tariff: str


@dataclass
class HdoData:
    """Parsed HDO data for one metering point."""

    fetched_on: date
    schedule_today: list[dict]
    schedule_tomorrow: list[dict]
    timeline: list[TimelineInterval]
    html_today: str

    def covers(self, now: datetime) -> bool:
        """Return True when the timeline still contains 'now'."""
        return bool(self.timeline) and (
            self.timeline[0].start <= now < self.timeline[-1].end
        )

    def interval_at(self, now: datetime) -> TimelineInterval | None:
        for iv in self.timeline:
            if iv.start <= now < iv.end:
                return iv
        return None

    def current_tariff(self, now: datetime) -> str | None:
        iv = self.interval_at(now)
        return iv.tariff if iv else None

    def next_start(self, tariff: str, now: datetime) -> datetime | None:
        for iv in self.timeline:
            if iv.start > now and iv.tariff == tariff:
                return iv.start
        return None

    def minutes_to(self, tariff: str, now: datetime) -> int | None:
        """Minutes until 'tariff' becomes active (0 when active now)."""
        if self.current_tariff(now) == tariff:
            return 0
        nxt = self.next_start(tariff, now)
        if nxt is None:
            return None
        return int((nxt - now).total_seconds() // 60)

    def next_boundary(self, now: datetime) -> datetime | None:
        for iv in self.timeline:
            if iv.start > now:
                return iv.start
            if iv.end > now:
                return iv.end
        return None


def _build_timeline(
    fetched_on: date, today: list[dict], tomorrow: list[dict]
) -> list[TimelineInterval]:
    timeline: list[TimelineInterval] = []
    for offset, schedule in ((0, today), (1, tomorrow)):
        day_start = dt_util.start_of_local_day(fetched_on + timedelta(days=offset))
        for item in schedule:
            try:
                sh, sm = item["start"].split(":")
                eh, em = item["end"].split(":")
                start = day_start + timedelta(hours=int(sh), minutes=int(sm))
                end = day_start + timedelta(hours=int(eh), minutes=int(em))
            except (KeyError, ValueError):
                continue
            if end <= start:
                continue
            timeline.append(
                TimelineInterval(start=start, end=end, tariff=item.get("tariff", VT))
            )
    timeline.sort(key=lambda iv: iv.start)
    return timeline


class PreHdoCoordinator(DataUpdateCoordinator[HdoData]):
    """Coordinator downloading the HDO schedule for one command (povel)."""

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, api: PreHdoApi
    ) -> None:
        try:
            interval = int(
                entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
            )
        except (TypeError, ValueError):
            interval = DEFAULT_UPDATE_INTERVAL
        self.povel: str = str(entry.data[CONF_POVEL])
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {self.povel}",
            update_interval=timedelta(minutes=interval),
        )
        self.api = api
        self._unsub_tick = None

    async def async_shutdown(self) -> None:
        """Cancel timers on unload."""
        self._cancel_tick()
        await super().async_shutdown()

    def _cancel_tick(self) -> None:
        if self._unsub_tick:
            self._unsub_tick()
            self._unsub_tick = None

    def _schedule_tick(self, data: HdoData) -> None:
        """Refresh entity states exactly when the tariff switches."""
        self._cancel_tick()
        boundary = data.next_boundary(dt_util.now())
        if boundary is None:
            return
        self._unsub_tick = async_track_point_in_time(
            self.hass, self._handle_tick, boundary + timedelta(seconds=2)
        )

    @callback
    def _handle_tick(self, _now: datetime) -> None:
        self._unsub_tick = None
        self.async_update_listeners()
        if self.data:
            self._schedule_tick(self.data)

    async def _async_update_data(self) -> HdoData:
        today = dt_util.now().date()
        try:
            html = await self.api.async_fetch_schedule_page(
                self.povel, today, today + timedelta(days=1)
            )
            schedules = await self.hass.async_add_executor_job(
                parse_schedules, html, today, today + timedelta(days=1)
            )
        except PreApiError as err:
            # The schedule is valid for the whole day - keep serving the
            # cached one during a PRE outage until it really expires.
            if self.data and self.data.covers(dt_util.now()):
                _LOGGER.warning(
                    "PRE fetch failed for povel %s, using cached schedule: %s",
                    self.povel,
                    err,
                )
                self._schedule_tick(self.data)
                return self.data
            raise UpdateFailed(f"Cannot load HDO data: {err}") from err

        schedule_today, schedule_tomorrow = schedules
        timeline = _build_timeline(today, schedule_today, schedule_tomorrow)
        data = HdoData(
            fetched_on=today,
            schedule_today=schedule_today,
            schedule_tomorrow=schedule_tomorrow,
            timeline=timeline,
            html_today=build_local_html(schedule_today, dt_util.now()),
        )
        self._schedule_tick(data)
        return data
