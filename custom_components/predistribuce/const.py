"""Konstanty integrace PRE Distribuce (HDO).

Poznámka k jazyku: kód a docstringy jsou anglicky (konvence Home Assistant),
uživatelská dokumentace v repozitáři je česky.
"""

from __future__ import annotations

import re
from datetime import time

DOMAIN = "predistribuce"

# --- Zdroj dat -------------------------------------------------------------

BASE_URL = "https://www.predistribuce.cz/cs/potrebuji-zaridit/zakaznici/stav-hdo/"

# Redirect mimo tyto hosty je odmítnut (ochrana proti přesměrování na cizí
# server, viz pre_api._get).
ALLOWED_HOSTS = frozenset({"www.predistribuce.cz", "predistribuce.cz"})

# URL se do textů průvodce a hlášení vkládají jako description_placeholders.
# Hassfest zakazuje URL přímo v strings.json / translations.
MOJE_PRE_URL = "https://www.pre.cz/cs/moje-pre/"
ISSUE_TRACKER_URL = "https://github.com/gadamcz/homeassistant-predistribuce/issues"

# --- Konfigurační klíče ----------------------------------------------------

CONF_POVEL = "povel"
CONF_TARIFF = "tariff"
CONF_NAME = "name"
CONF_UPDATE_INTERVAL = "update_interval"

# Rozvrh HDO je zveřejněn na celý den dopředu, takže časté stahování nic
# nepřináší. Hodinový interval je kompromis: `_needs_fetch()` většinu cyklů
# přeskočí bez dotazu na síť, ale změnu zítřejšího rozvrhu integrace zachytí
# do hodiny.
DEFAULT_UPDATE_INTERVAL = 60  # minut
MIN_UPDATE_INTERVAL = 15
MAX_UPDATE_INTERVAL = 1440

# Lokální přepočet odvozených hodnot (minuty do NT/VT, poloha značky "teď").
# Nestahuje nic ze sítě.
LOCAL_TICK_SECONDS = 60

# Cílený refresh krátce po půlnoci, aby "zítřek" korektně přešel na "dnešek".
DAILY_REFRESH_AT = time(hour=0, minute=2)

# Backoff při opakovaném selhání stahování (minuty), poslední hodnota se
# opakuje. Drží se v mezích, aby se PRE nezahltila.
RETRY_BACKOFF_MINUTES = (2, 5, 15, 30, 60)

# PRE nezveřejňuje zítřejší rozvrh hned ráno. Před touto hodinou se jeho
# chybějící přítomnost nepovažuje za důvod k dalšímu stažení.
TOMORROW_REQUIRED_AFTER_HOUR = 18

# Po tolika po sobě jdoucích selháních parsování se založí "repair" issue.
PARSE_FAILURES_BEFORE_ISSUE = 3
ISSUE_PARSE_FAILED = "parse_failed"

# --- Legacy YAML (import flow) ---------------------------------------------

LEGACY_CONF_CMD = "receiver_command_id"
LEGACY_CONF_SENSOR_NAME = "sensor_name"

# --- Validace --------------------------------------------------------------

# Povel je krátký alfanumerický kód (např. 501, A1B). Přísný regex je
# primární obranou proti injektáži do URL dotazu.
POVEL_RE = re.compile(r"^[A-Za-z0-9_]{1,10}$")

# --- Ostatní ---------------------------------------------------------------

ATTRIBUTION = "Data: PREdistribuce, a. s."
MANUFACTURER = "PREdistribuce, a. s."

NT = "NT"  # nízký tarif — hodnota v atributech rozvrhu
VT = "VT"  # vysoký tarif

# Stavy enum senzoru. Home Assistant (hassfest) vyžaduje u překladových klíčů
# stavů malá písmena, takže se pro senzor převádějí.
TARIFF_STATES = ("nt", "vt")
