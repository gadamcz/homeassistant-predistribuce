"""PRE Distribuce binary sensor - low tariff (HDO) active."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

import homeassistant.helpers.config_validation as cv
from homeassistant.components.binary_sensor import (
    PLATFORM_SCHEMA as BINARY_SENSOR_PLATFORM_SCHEMA,
    BinarySensorEntity,
)
from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import PreConfigEntry
from .const import (
    ATTRIBUTION,
    CONF_TARIFF,
    DOMAIN,
    LEGACY_CONF_CMD,
    LEGACY_CONF_SENSOR_NAME,
    MANUFACTURER,
    NT,
)
from .coordinator import PreHdoCoordinator

_LOGGER = logging.getLogger(__name__)

# Legacy YAML schema - kept only so existing configs import cleanly.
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
        "YAML configuration of 'predistribuce' is deprecated and has been"
        " imported into the UI; you can remove it from configuration.yaml"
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
    coordinator: PreHdoCoordinator = entry.runtime_data
    async_add_entities([PreHdoBinarySensor(coordinator, entry)])


class PreHdoBinarySensor(CoordinatorEntity[PreHdoCoordinator], BinarySensorEntity):
    """True while the low tariff (NT) is active."""

    _attr_has_entity_name = True
    _attr_translation_key = "hdo_state"
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: PreHdoCoordinator, entry: PreConfigEntry) -> None:
        super().__init__(coordinator)
        povel = coordinator.povel
        # Unique id kept identical with v1.x so existing entity ids
        # (e.g. binary_sensor.hdo_501) survive the upgrade.
        self._attr_unique_id = f"{DOMAIN}-binary-{povel}-0"
        tariff = entry.data.get(CONF_TARIFF) or None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, povel)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=f"HDO povel {povel}" + (f", sazba {tariff}" if tariff else ""),
            configuration_url=(
                "https://www.predistribuce.cz/cs/potrebuji-zaridit/zakaznici/stav-hdo/"
            ),
        )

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
        next_vt = data.next_start("VT", now)
        return {
            "html_values": data.html_today,
            "schedule_today": data.schedule_today,
            "schedule_tomorrow": data.schedule_tomorrow,
            "minutes_to_next_nt": data.minutes_to(NT, now),
            "minutes_to_next_vt": data.minutes_to("VT", now),
            "next_nt_start": next_nt.isoformat() if next_nt else None,
            "next_vt_start": next_vt.isoformat() if next_vt else None,
        }
