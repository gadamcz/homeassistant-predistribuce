"""PRE Distribuce sensors — current tariff, minutes to switch, next switch."""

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
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import PreConfigEntry
from .const import DOMAIN, NT, TARIFF_STATES, VT
from .coordinator import HdoData, PreHdoCoordinator
from .entity import PreHdoEntity


@dataclass(frozen=True, kw_only=True)
class PreHdoSensorDescription(SensorEntityDescription):
    """Describes a PRE HDO sensor."""

    value_fn: Callable[[HdoData, datetime], Any]
    # Part of the unique id; kept stable forever so entity ids survive upgrades.
    unique_suffix: str


SENSORS: tuple[PreHdoSensorDescription, ...] = (
    PreHdoSensorDescription(
        key="tariff",
        translation_key="tariff",
        device_class=SensorDeviceClass.ENUM,
        options=list(TARIFF_STATES),
        unique_suffix="tariff",
        # Lowercased: enum state translation keys must be slugs.
        value_fn=lambda data, now: (
            tariff.lower() if (tariff := data.current_tariff(now)) else None
        ),
    ),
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


class PreHdoSensor(PreHdoEntity, SensorEntity):
    """A sensor computed from the HDO schedule at the current time."""

    entity_description: PreHdoSensorDescription

    def __init__(
        self,
        coordinator: PreHdoCoordinator,
        entry: PreConfigEntry,
        description: PreHdoSensorDescription,
    ) -> None:
        super().__init__(coordinator, entry)
        self.entity_description = description
        self._attr_unique_id = (
            f"{DOMAIN}-{description.unique_suffix}-{coordinator.povel}"
        )

    @property
    def native_value(self) -> Any:
        """Return the value computed from the schedule right now."""
        data = self.coordinator.data
        if data is None:
            return None
        return self.entity_description.value_fn(data, dt_util.now())
