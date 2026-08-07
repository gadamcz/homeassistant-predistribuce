"""PRE Distribuce binary sensor — low tariff (HDO) active."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.binary_sensor import (
    PLATFORM_SCHEMA as BINARY_SENSOR_PLATFORM_SCHEMA,
)
from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
)
from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import PreConfigEntry
from .const import DOMAIN, LEGACY_CONF_CMD, LEGACY_CONF_SENSOR_NAME, NT, VT
from .coordinator import PreHdoCoordinator
from .entity import PreHdoEntity

_LOGGER = logging.getLogger(__name__)

# Legacy YAML schema — kept only so pre-2.0 configurations import cleanly.
PLATFORM_SCHEMA = BINARY_SENSOR_PLATFORM_SCHEMA.extend(
    {
        vol.Required(LEGACY_CONF_CMD): cv.string,
        vol.Optional(LEGACY_CONF_SENSOR_NAME): cv.string,
        vol.Optional("periods"): cv.ensure_list,
    },
    extra=vol.ALLOW_EXTRA,
)


async def async_setup_platform(hass, config, add_entities, discovery_info=None):
    """Import legacy YAML configuration into a config entry."""
    _LOGGER.warning(
        "YAML configuration of 'predistribuce' is deprecated; it has been"
        " imported into the UI and can be removed from configuration.yaml"
    )
    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_IMPORT}, data=dict(config)
        )
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PreConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the HDO binary sensor for a metering point."""
    async_add_entities([PreHdoBinarySensor(entry.runtime_data, entry)])


class PreHdoBinarySensor(PreHdoEntity, BinarySensorEntity):
    """True while the low tariff (NT) is active."""

    _attr_translation_key = "hdo_state"

    # These attributes are large and/or change every minute (the countdowns
    # and the "now" marker). Keeping them out of the recorder avoids writing
    # megabytes of duplicate data per day. Note this does not stop the state
    # row itself from being written every minute — see README, section
    # "Zátěž a recorder", for how to exclude the entity entirely.
    _unrecorded_attributes = frozenset(
        {
            "html_values",
            "schedule_today",
            "schedule_tomorrow",
            "minutes_to_next_nt",
            "minutes_to_next_vt",
            "next_nt_start",
            "next_vt_start",
            "now_minutes",
            "today_date",
            "data_stale",
        }
    )

    def __init__(self, coordinator: PreHdoCoordinator, entry: PreConfigEntry) -> None:
        super().__init__(coordinator, entry)
        # Unique id is identical to v1.x so existing entity ids
        # (e.g. binary_sensor.hdo_501) survive the upgrade.
        self._attr_unique_id = f"{DOMAIN}-binary-{coordinator.povel}-0"

    @property
    def is_on(self) -> bool | None:
        """Return True while NT is active."""
        data = self.coordinator.data
        if data is None:
            return None
        tariff = data.current_tariff(dt_util.now())
        return tariff == NT if tariff else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Attributes kept backward compatible with v1.x."""
        data = self.coordinator.data
        if data is None:
            return None
        now = dt_util.now()
        next_nt = data.next_start(NT, now)
        next_vt = data.next_start(VT, now)
        return {
            "html_values": self.coordinator.render_html(now),
            "schedule_today": data.schedule_for(now.date()),
            "schedule_tomorrow": data.schedule_for(now.date() + timedelta(days=1)),
            "minutes_to_next_nt": data.minutes_to(NT, now),
            "minutes_to_next_vt": data.minutes_to(VT, now),
            "next_nt_start": next_nt.isoformat() if next_nt else None,
            "next_vt_start": next_vt.isoformat() if next_vt else None,
            # Server-side clock, so the Lovelace card can position the "now"
            # marker without trusting the browser's timezone.
            "now_minutes": now.hour * 60 + now.minute,
            "today_date": now.date().isoformat(),
            # True while PRE is unreachable and a cached schedule is served.
            "data_stale": data.stale,
        }
