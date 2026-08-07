"""Shared entity base for PRE Distribuce."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import ATTRIBUTION, BASE_URL, CONF_TARIFF, DOMAIN, MANUFACTURER
from .coordinator import PreHdoCoordinator


class PreHdoEntity(CoordinatorEntity[PreHdoCoordinator]):
    """Base entity binding all entities of one metering point to one device."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: PreHdoCoordinator, entry) -> None:
        super().__init__(coordinator)
        povel = coordinator.povel
        tariff = entry.data.get(CONF_TARIFF) or None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, povel)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=f"HDO povel {povel}" + (f", sazba {tariff}" if tariff else ""),
            configuration_url=BASE_URL,
        )

    @property
    def available(self) -> bool:
        """Available while a schedule covering the current moment is known.

        A cached schedule is still perfectly valid during a PRE outage, so the
        entity deliberately stays available instead of following the plain
        "last update succeeded" rule — and ``_handle_failure`` keeps
        ``last_update_success`` True precisely so this holds. ``super()`` (which
        is just ``coordinator.last_update_success``) is still consulted, so a
        genuine failure with no usable cache does mark the entity unavailable.
        """
        data = self.coordinator.data
        return super().available and data is not None and data.covers(dt_util.now())
