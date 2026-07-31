"""PRE Distribuce sensors - minutes to tariff switch, next switch times."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import PreConfigEntry
from .const import ATTRIBUTION, DOMAIN, MANUFACTURER, NT, VT
from .coordinator import HdoData, PreHdoCoordinator


@dataclass(frozen=True, kw_only=True)
class PreHdoSensorDescription(SensorEntityDescription):
    """Describes a PRE HDO sensor."""

    value_fn: Callable[[HdoData, datetime], Any]
    unique_suffix: str


SENSORS: tuple[PreHdoSensorDescription, ...] = (
    PreHdoSensorDescription(
        key="minutes_to_nt",
        translation_key="minutes_to_nt",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        # Suffix kept identical with the v1.x 'timer' sensor unique id.
        unique_suffix="timer",
        value_fn=lambda data, now: data.minutes_to(NT, now),
    ),
    PreHdoSensorDescription(
        key="minutes_to_vt",
        translation_key="minutes_to_vt",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        unique_suffix="timer-vt",
        value_fn=lambda data, now: data.minutes_to(VT, now),
    ),
    PreHdoSensorDescription(
        key="next_nt_start",
        translation_key="next_nt_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        unique_suffix="next-nt",
        value_fn=lambda data, now: data.next_start(NT, now),
    ),
    PreHdoSensorDescription(
        key="next_vt_start",
        translation_key="next_vt_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        unique_suffix="next-vt",
        value_fn=lambda data, now: data.next_start(VT, now),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PreConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up HDO sensors for a metering point."""
    coordinator: PreHdoCoordinator = entry.runtime_data
    async_add_entities(
        PreHdoSensor(coordinator, entry, description) for description in SENSORS
    )


class PreHdoSensor(CoordinatorEntity[PreHdoCoordinator], SensorEntity):
    """A sensor computed from the HDO schedule."""

    entity_description: PreHdoSensorDescription
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(
        self,
        coordinator: PreHdoCoordinator,
        entry: PreConfigEntry,
        description: PreHdoSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        povel = coordinator.povel
        suffix = description.unique_suffix
        self._attr_unique_id = f"{DOMAIN}-{suffix}-{povel}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, povel)})

    @property
    def native_value(self) -> Any:
        """Return the value computed from the schedule at the current time."""
        data = self.coordinator.data
        if data is None:
            return None
        return self.entity_description.value_fn(data, dt_util.now())
