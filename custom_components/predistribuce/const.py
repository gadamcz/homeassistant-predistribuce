"""Constants for the PRE Distribuce integration."""

from __future__ import annotations

import re

DOMAIN = "predistribuce"

BASE_URL = "https://www.predistribuce.cz/cs/potrebuji-zaridit/zakaznici/stav-hdo/"

CONF_POVEL = "povel"
CONF_TARIFF = "tariff"
CONF_NAME = "name"
CONF_UPDATE_INTERVAL = "update_interval"

DEFAULT_UPDATE_INTERVAL = 30  # minutes
MIN_UPDATE_INTERVAL = 15
MAX_UPDATE_INTERVAL = 180

# Legacy YAML keys (import flow)
LEGACY_CONF_CMD = "receiver_command_id"
LEGACY_CONF_SENSOR_NAME = "sensor_name"

POVEL_RE = re.compile(r"^[A-Za-z0-9_]{1,10}$")

ATTRIBUTION = "Data: PREdistribuce, a. s."
MANUFACTURER = "PREdistribuce, a. s."

NT = "NT"
VT = "VT"
