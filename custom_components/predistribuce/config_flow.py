"""Config flow (wizard) for PRE Distribuce."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_NAME,
    CONF_POVEL,
    CONF_TARIFF,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    LEGACY_CONF_CMD,
    LEGACY_CONF_SENSOR_NAME,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
    MOJE_PRE_URL,
)
from .pre_api import (
    InvalidPovel,
    PreApiError,
    PreConnectionError,
    PreHdoApi,
    parse_povel_options,
    parse_schedules,
    validate_povel,
)

_LOGGER = logging.getLogger(__name__)


class PreDistribuceConfigFlow(ConfigFlow, domain=DOMAIN):
    """Wizard: pick the HDO command (metering point) and optional metadata."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        self._povel_options: list[tuple[str, str]] | None = None

    def _api(self) -> PreHdoApi:
        return PreHdoApi(async_get_clientsession(self.hass))

    async def _async_get_povel_options(self) -> list[tuple[str, str]]:
        """Fetch the list of HDO commands from PRE (best effort, cached)."""
        if self._povel_options is None:
            try:
                html = await self._api().async_fetch_default_page()
                self._povel_options = await self.hass.async_add_executor_job(
                    parse_povel_options, html
                )
            except PreApiError as err:
                _LOGGER.warning("Cannot load the HDO command list from PRE: %s", err)
                self._povel_options = []
        return self._povel_options

    async def _async_validate(self, povel: str) -> str | None:
        """Try to download and parse the schedule. Returns an error key."""
        try:
            povel = validate_povel(povel)
            today = dt_util.now().date()
            html = await self._api().async_fetch_schedule_page(
                povel, today, today + timedelta(days=1)
            )
            await self.hass.async_add_executor_job(
                parse_schedules, html, today, today + timedelta(days=1)
            )
        except InvalidPovel:
            return "invalid_povel"
        except PreConnectionError:
            return "cannot_connect"
        except PreApiError:
            return "no_data"
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """First (and only) wizard step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            povel = str(user_input[CONF_POVEL]).strip()
            # Abort duplicates before spending a network round trip.
            await self.async_set_unique_id(povel)
            self._abort_if_unique_id_configured()

            if error := await self._async_validate(povel):
                errors["base"] = error
            else:
                tariff = (user_input.get(CONF_TARIFF) or "").strip()
                name = (user_input.get(CONF_NAME) or "").strip()
                title = name or (f"HDO {povel}" + (f" ({tariff})" if tariff else ""))
                return self.async_create_entry(
                    title=title,
                    data={CONF_POVEL: povel, CONF_TARIFF: tariff, CONF_NAME: name},
                )

        options = await self._async_get_povel_options()
        schema = vol.Schema(
            {
                vol.Required(CONF_POVEL): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=value, label=label)
                            for value, label in options
                        ],
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                        sort=False,
                    )
                ),
                vol.Optional(CONF_TARIFF): TextSelector(),
                vol.Optional(CONF_NAME): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            # Hassfest zakazuje URL v textech, proto placeholder.
            description_placeholders={"portal_url": MOJE_PRE_URL},
        )

    async def async_step_import(self, import_config: dict) -> ConfigFlowResult:
        """Import a legacy YAML platform configuration."""
        try:
            povel = validate_povel(import_config.get(LEGACY_CONF_CMD, ""))
        except InvalidPovel:
            return self.async_abort(reason="invalid_povel")
        await self.async_set_unique_id(povel)
        self._abort_if_unique_id_configured()
        name = str(import_config.get(LEGACY_CONF_SENSOR_NAME, "")).strip()
        return self.async_create_entry(
            title=name or f"HDO {povel}",
            data={CONF_POVEL: povel, CONF_TARIFF: "", CONF_NAME: name},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Create the options flow."""
        return PreDistribuceOptionsFlow()


class PreDistribuceOptionsFlow(OptionsFlow):
    """Options: how often to re-download the schedule."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            interval = int(user_input[CONF_UPDATE_INTERVAL])
            interval = max(MIN_UPDATE_INTERVAL, min(MAX_UPDATE_INTERVAL, interval))
            return self.async_create_entry(data={CONF_UPDATE_INTERVAL: interval})

        current = self.config_entry.options.get(
            CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
        )
        schema = vol.Schema(
            {
                vol.Required(CONF_UPDATE_INTERVAL, default=current): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_UPDATE_INTERVAL,
                        max=MAX_UPDATE_INTERVAL,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="min",
                    )
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
