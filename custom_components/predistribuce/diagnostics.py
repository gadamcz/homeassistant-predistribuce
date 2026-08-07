"""Diagnostics support for PRE Distribuce.

There are no credentials to protect: the integration reads a public page and
stores no secrets. The HDO command (``povel``) is deliberately *not* redacted
— it is shared by a whole locality, it is part of every entity id, and it is
the single most useful value when triaging a parsing bug.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import PreConfigEntry
from .const import NT, VT


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PreConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    now = dt_util.now()

    payload: dict[str, Any] = {
        "entry": {
            "title": entry.title,
            "unique_id": entry.unique_id,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "coordinator": {
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
            "last_update_success": coordinator.last_update_success,
            "last_error": coordinator.last_error,
        },
    }

    if data is None:
        payload["data"] = None
        return payload

    payload["data"] = {
        "fetched_at": data.fetched_at.isoformat(),
        "parse_strategy": data.strategy,
        "serving_cache": data.stale,
        "days": {day.isoformat(): schedule for day, schedule in data.days.items()},
        "timeline_intervals": len(data.timeline),
        "covers_now": data.covers(now),
        "current_tariff": data.current_tariff(now),
        "minutes_to_nt": data.minutes_to(NT, now),
        "minutes_to_vt": data.minutes_to(VT, now),
        "next_boundary": (
            boundary.isoformat()
            if (boundary := data.next_boundary(now)) is not None
            else None
        ),
    }
    return payload
