"""PRE Distribuce integration — HDO low/high tariff schedule."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .coordinator import PreHdoCoordinator
from .pre_api import PreHdoApi

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]

PreConfigEntry = ConfigEntry  # runtime_data: PreHdoCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: PreConfigEntry) -> bool:
    """Set up a metering point (HDO command) from a config entry."""
    api = PreHdoApi(async_get_clientsession(hass))
    coordinator = PreHdoCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: PreConfigEntry) -> None:
    """Reload the entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PreConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator: PreHdoCoordinator = entry.runtime_data
    await coordinator.async_shutdown()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
