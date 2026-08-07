# PRE Distribuce (HDO) pro Home Assistant

[![hacs][hacs-badge]][hacs-url]
[![validate](https://github.com/gadamcz/homeassistant-predistribuce/actions/workflows/validate.yml/badge.svg)](https://github.com/gadamcz/homeassistant-predistribuce/actions/workflows/validate.yml)
[![license](https://img.shields.io/github/license/gadamcz/homeassistant-predistribuce.svg)](LICENSE)

Integrace pro [Home Assistant](https://www.home-assistant.io) zobrazující stav a rozvrh **HDO** (nízký / vysoký tarif) v distribuční síti PREdistribuce, a. s. (Praha a Roztoky). Data se čtou z veřejné stránky [predistribuce.cz](https://www.predistribuce.cz/cs/potrebuji-zaridit/zakaznici/stav-hdo/).

*A Home Assistant integration showing the current HDO (low/high tariff) state and schedule for the PREdistribuce grid in Prague, Czechia. UI-configurable, bilingual (CS/EN). Documentation is in Czech.*

---

## Co integrace umí

- **Rozvrh na dnešek i zítřek** — ne jen aktuální stav, ale celý plán spínání
- **Přesné přepínání** — NT/VT se přepne v okamžik skutečné změny tarifu, ne až při dalším stažení dat
- **Šetrná k prostředkům** — rozvrh platí celý den, takže se stahuje jednotky požadavků denně; odvozené hodnoty se počítají lokálně
- **Odolná proti výpadkům** — když je predistribuce.cz nedostupná, jede se z poslední platné cache a stav se označí jako `data_stale`
- **Odolná proti změně stránky** — dvě nezávislé strategie parsování; když selžou obě, založí se hlášení v panelu *Oprava* (Repairs)
- **Průvodce nastavením** — povel HDO se vybírá z číselníku načteného živě z webu PRE
- **Vlastní Lovelace karta** — grafický rozvrh na dnešek a zítřek (přibalená v repozitáři)
- Čeština i angličtina

## Entity

Každé odběrné místo (jeden povel HDO) je jedno zařízení s těmito entitami:

| Entita | Typ | Popis |
| --- | --- | --- |
| `binary_sensor.hdo_<povel>` | `on` / `off` | `on` = právě běží nízký tarif |
| `sensor.hdo_<povel>_tarif` | `nt` / `vt` | aktuální tarif (enum, v UI „Nízký / Vysoký tarif") |
| `sensor.hdo_<povel>_minut_do_nt` | minuty | kolik zbývá do nízkého tarifu (0 = běží) |
| `sensor.hdo_<povel>_minut_do_vt` | minuty | kolik zbývá do vysokého tarifu (0 = běží) |
| `sensor.hdo_<povel>_pristi_nt` | timestamp | kdy začne příští nízký tarif |
| `sensor.hdo_<povel>_pristi_vt` | timestamp | kdy začne příští vysoký tarif |

### Atributy binary senzoru

| Atribut | Popis |
| --- | --- |
| `schedule_today` | seznam intervalů `{start, end, tariff}` na dnešek, souvisle od `00:00` do `24:00` |
| `schedule_tomorrow` | totéž na zítřek (prázdné, dokud PRE zítřek nezveřejní) |
| `minutes_to_next_nt`, `minutes_to_next_vt` | minuty do přepnutí (0 = tarif běží) |
| `next_nt_start`, `next_vt_start` | ISO timestamp v lokálním čase |
| `now_minutes`, `today_date` | serverový čas a datum — používá je Lovelace karta |
| `html_values` | hotové HTML pruhu rozvrhu (pro `custom:html-card`) |
| `data_stale` | `true`, pokud se právě servíruje cache, protože PRE je nedostupná |

## Instalace

### HACS (doporučeno)

1. HACS → tři tečky vpravo nahoře → **Custom repositories**
2. Vlož `https://github.com/gadamcz/homeassistant-predistribuce`, kategorie **Integration**
3. Nainstaluj **PRE Distribuce (HDO)** a restartuj Home Assistant

### Ručně

Zkopíruj složku `custom_components/predistribuce` do `config/custom_components/` a restartuj HA.

## Nastavení

**Nastavení → Zařízení a služby → Přidat integraci → PRE Distribuce**, pak vyber povel HDO svého odběrného místa. Seznam povelů se načítá živě z webu PRE; kód lze zadat i ručně.

### Kde zjistím svůj povel HDO?

1. **Portál Moje PRE** — po přihlášení na <https://www.pre.cz/cs/moje-pre/> najdeš v přehledu účtu tabulku **„Časy spínání (HDO nebo AMM)"**. Jsou v ní všechny povely tvého odběrného místa — pro sledování tarifu vyber ten označený **„odblokování NT"** (např. 501); ostatní povely spínají spotřebiče (např. 502) či ohřev TUV (např. 505).
2. **Elektroměr** — u elektroměrů se zabudovaným přijímačem HDO je kód uveden přímo na elektroměru; povel pro přepínání tarifu bývá označen **K1** (K2/K3 spínají spotřebiče, K4 je servisní).
3. **Samostatný přijímač HDO** — krabička v rozvaděči obvykle poblíž elektroměru; kód je na **žluté či bílé nálepce**.

> **Pozor:** povel není daný sazbou (D25d, D57d…). Sazba určuje jen počet hodin NT; konkrétní povel se liší podle lokality — sousedé se stejnou sazbou mohou mít různé povely.

### Interval aktualizace

V nastavení integrace (ozubené kolo) lze změnit interval stahování, výchozí je **60 minut** (rozsah 15–1440). Neznamená to 24 požadavků denně: rozvrh se zveřejňuje na celé dny, takže integrace většinu cyklů přeskočí, aniž by se dotkla sítě. Navíc sama stahuje krátce po půlnoci a odvozené hodnoty (minuty do přepnutí, značka „teď") přepočítává lokálně každou minutu. Reálně to vychází na jednotky požadavků denně.

---

## Dashboard karta

Repozitář obsahuje kartu **PRE Schedule Bar**, která vykreslí rozvrh na **dnešek i zítřek** s barevným rozlišením nízkého a vysokého tarifu, hodinovou stupnicí a červenou značkou aktuálního času.

```
┌────────────────────────────────────────────────┐
│ HDO – PRE distribuce                           │
│                                                │
│ pátek 7. 8.              nízký tarif celkem: 20 h │
│ ████░░████████░░██████████│███████░░█████░░███ │
│ 0     6      12      18     24                 │
│                                                │
│ sobota 8. 8.             nízký tarif celkem: 20 h │
│ ████░░████████░░████████████████░░█████░░████  │
│ 0     6      12      18     24                 │
│                                                │
│ ■ Nízký tarif  ■ Vysoký tarif   teď: vysoký tarif │
└────────────────────────────────────────────────┘
```

### Instalace karty

1. Zkopíruj `www/pre-schedule-bar.js` z tohoto repozitáře do `config/www/pre-schedule-bar.js`
   (přes add-on *File editor*, Samba nebo SSH).
2. **Nastavení → Dashboardy → tři tečky → Zdroje → Přidat zdroj**
   - URL: `/local/pre-schedule-bar.js?v=1`
   - Typ: **JavaScript modul**
3. Obnov stránku prohlížeče s vymazanou cache (Ctrl/Cmd + Shift + R).

> Verzovací parametr `?v=1` zvyš pokaždé, když soubor aktualizuješ — jinak prohlížeč servíruje starou verzi z cache.

### Přidání karty na dashboard

Dashboard → **Upravit** → **Přidat kartu** → dole **Ruční** a vlož:

```yaml
type: custom:pre-schedule-bar
entity: binary_sensor.hdo_501
title: HDO – PRE distribuce
show_tomorrow: true
grid_options:
  columns: full
  rows: auto
```

| Volba | Výchozí | Popis |
| --- | --- | --- |
| `entity` | — | povinná, binary senzor integrace |
| `title` | `HDO – PRE distribuce` | hlavička karty |
| `show_tomorrow` | `true` | `false` zobrazí jen dnešek |

Nahraď `binary_sensor.hdo_501` svou entitou (číslo odpovídá tvému povelu).

### Doplňková karta s čísly

Karta výše ukazuje rozvrh graficky; k ní se hodí obyčejná `entities` karta s konkrétními hodnotami:

```yaml
type: entities
title: PRE distribuce — HDO
entities:
  - entity: binary_sensor.hdo_501
    name: Nízký tarif právě teď
    icon: mdi:flash
  - entity: sensor.hdo_501_minut_do_nt
    name: Minut do příštího NT
  - entity: sensor.hdo_501_minut_do_vt
    name: Minut do příštího VT
  - entity: sensor.hdo_501_pristi_nt
    name: Příští NT začíná
  - entity: sensor.hdo_501_pristi_vt
    name: Příští VT začíná
```

### Varianta bez vlastní karty

Kdo nechce instalovat JS zdroj, může použít atribut `html_values` a [HTML Jinja2 Template card](https://github.com/PiotrMachowski/Home-Assistant-Lovelace-HTML-Jinja2-Template-card) z HACS:

```yaml
type: custom:html-card
title: PRE tarif
content: |
  [[ binary_sensor.hdo_501.attributes.html_values ]]
```

Tato varianta zobrazuje jen dnešek a nemá hodinovou stupnici.

---

## Automatizace

Zapnout bojler, jakmile začne nízký tarif:

```yaml
automation:
  - alias: "Bojler jen v nízkém tarifu"
    triggers:
      - trigger: state
        entity_id: binary_sensor.hdo_501
        to: "on"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.bojler
```

Spustit pračku jen tehdy, když nízký tarif vydrží aspoň další 2 hodiny:

```yaml
    conditions:
      - condition: state
        entity_id: binary_sensor.hdo_501
        state: "on"
      - condition: numeric_state
        entity_id: sensor.hdo_501_minut_do_vt
        above: 120
```

Předehřát 15 minut před začátkem nízkého tarifu (timestamp senzor):

```yaml
    triggers:
      - trigger: template
        value_template: >
          {{ as_timestamp(states('sensor.hdo_501_pristi_nt'), 0)
             - as_timestamp(now()) | int < 900 }}
```

## Zátěž a recorder

Senzory s odpočtem v minutách se mění každou minutu, takže do databáze zapisují ~1 440 řádků denně. Objemné atributy (`schedule_today`, `html_values`, …) se do recorderu neukládají vůbec, ale samotné řádky stavů ano. Když ti to vadí, přidej do `configuration.yaml`:

```yaml
recorder:
  exclude:
    entities:
      - sensor.hdo_501_minut_do_nt
      - sensor.hdo_501_minut_do_vt
```

Historii nízkého tarifu ti i tak zachová `binary_sensor.hdo_501`, který zapisuje jen při skutečném přepnutí.

## Řešení potíží

| Projev | Co s tím |
| --- | --- |
| Entity jsou `unavailable` hned po instalaci | Zkontroluj povel; při špatném kódu PRE vrátí stránku bez rozvrhu. Chybu uvidíš v protokolu. |
| V panelu *Oprava* se objeví „Změnila se struktura stránky PRE" | PRE přestavěla web. Nahlas [issue](https://github.com/gadamcz/homeassistant-predistribuce/issues) a přilož diagnostiku. |
| Karta se nezobrazuje, v konzoli `custom element doesn't exist` | Zdroj není zaregistrovaný nebo je v cache stará verze — zvyš `?v=` a tvrdě obnov stránku. |
| Atribut `data_stale` je `true` | PRE je momentálně nedostupná; jede se z cache. Samo se srovná. |

Podrobný protokol zapneš v `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.predistribuce: debug
```

Diagnostiku ke stažení najdeš v **Nastavení → Zařízení a služby → PRE Distribuce → ⋮ → Stáhnout diagnostiku**. Neobsahuje žádné přihlašovací údaje — integrace čte jen veřejnou stránku.

## Migrace ze starší verze

Verze 2.1.0 je zpětně kompatibilní s 2.0.x: `unique_id` entit se nezměnily, takže **entity ID i historie zůstávají zachované**. Po nasazení stačí restart Home Assistantu.

Starý YAML zápis `binary_sensor: platform: predistribuce` (verze 1.x) se při startu automaticky naimportuje do config entry; poté ho lze z `configuration.yaml` smazat.

> **Kolize s původní integrací:** tento projekt používá stejnou doménu `predistribuce` jako [slesinger/HomeAssistant-PREdistribuce](https://github.com/slesinger/HomeAssistant-PREdistribuce), aby zůstala zachována entity ID. Nelze mít nainstalované obě naráz — původní nejdřív odinstaluj.

## Vývoj

Vývojářská dokumentace (architektura, datový tok, jak přidat entitu, jak opravit parser) je v **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

```bash
python -m venv .venv && source .venv/bin/activate
pip install homeassistant -r requirements-test.txt
pytest -q      # 95 testů, ~1,5 s
ruff check .
```

## Changelog

Viz [CHANGELOG.md](CHANGELOG.md).

## Poděkování a licence

Kód je napsán od nuly. Za myšlenku a průkopnickou práci patří dík původní integraci [slesinger/HomeAssistant-PREdistribuce](https://github.com/slesinger/HomeAssistant-PREdistribuce).

Data poskytuje PREdistribuce, a. s. Projekt s ní není nijak spojen ani jí není podporován.

[MIT](LICENSE)

[hacs-badge]: https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=flat
[hacs-url]: https://github.com/hacs/integration
