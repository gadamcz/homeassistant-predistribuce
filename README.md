# PRE Distribuce (HDO) pro Home Assistant

Integrace pro [Home Assistant](https://www.home-assistant.io) zobrazující stav a rozvrh **HDO** (nízký/vysoký tarif) v distribuční síti PREdistribuce, a. s. (Praha a Roztoky). Data se načítají z [predistribuce.cz](https://www.predistribuce.cz/cs/potrebuji-zaridit/zakaznici/stav-hdo/).

*A Home Assistant integration showing the current HDO (low/high tariff) state and schedule for the PREdistribuce grid (Prague, CZ). Fully configurable from the UI, bilingual (CS/EN).*

Kód je napsán od nuly (licence MIT). Za myšlenku a průkopnickou práci patří dík původní integraci [slesinger/HomeAssistant-PREdistribuce](https://github.com/slesinger/HomeAssistant-PREdistribuce).

## Funkce

- **Průvodce nastavením (config flow)** – odběrné místo se přidává v UI, povel HDO se vybírá z číselníku načteného živě z webu PRE (lze zadat i ručně); volitelně sazba a název
- **Přesné přepínání** – stav NT/VT se přepne přesně v čase přepnutí podle rozvrhu, ne až při další aktualizaci
- **Odolnost proti výpadkům PRE** – rozvrh platí celý den, při nedostupnosti webu se dojíždí z poslední platné cache
- Binary sensor **Nízký tarif (HDO)** (`on` = NT) s atributy `schedule_today`, `schedule_tomorrow`, `minutes_to_next_nt/vt`, `next_nt_start`, `next_vt_start` a lokálně generovaným `html_values`
- Senzory **minut do NT/VT** a **timestampy příštího NT/VT** (ideální pro automatizace)
- Čeština i angličtina, konfigurovatelný interval aktualizace (15–180 min)

## Instalace

### HACS (doporučeno)

1. HACS → tři tečky → **Custom repositories** → vlož URL tohoto repozitáře, kategorie **Integration**
2. Nainstaluj **PRE Distribuce (HDO)** a restartuj Home Assistant

### Ručně

Zkopíruj `custom_components/predistribuce` do `config/custom_components/` a restartuj HA.

## Nastavení

**Nastavení → Zařízení a služby → Přidat integraci → PRE Distribuce** a vyber povel HDO svého odběrného místa.

### Kde zjistím svůj povel HDO?

1. **Portál Moje PRE** – po přihlášení na <https://www.pre.cz/cs/moje-pre/> najdeš v přehledu účtu tabulku **„Časy spínání (HDO nebo AMM)“**. Jsou v ní všechny povely tvého odběrného místa – pro sledování tarifu vyber ten označený **„odblokování NT“** (např. 501); ostatní povely spínají spotřebiče (např. 502) či ohřev TUV (např. 505).
2. **Elektroměr** – u elektroměrů se zabudovaným přijímačem HDO je kód uveden přímo na elektroměru (povel pro přepínání tarifu bývá označen **K1**; K2/K3 spínají spotřebiče, K4 je servisní).
3. **Samostatný přijímač HDO** – krabička na rozvodné desce či v rozvaděči obvykle poblíž elektroměru; kód je na **žluté či bílé nálepce**.

> Pozor: povel není daný sazbou (D25d, D57d…). Sazba určuje jen počet hodin NT; konkrétní povel se liší podle lokality – sousedé se stejnou sazbou mohou mít různé povely.

## Příklad automatizace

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

Nebo spuštění spotřebiče s předstihem podle timestampu: `sensor.*_next_nt_start` (device_class `timestamp`).

## Migrace z verze 1.x (YAML)

Starý zápis `binary_sensor: platform: predistribuce` se při startu automaticky naimportuje do config entry a poté ho lze z `configuration.yaml` smazat. Entity ID hlavního senzoru (např. `binary_sensor.hdo_501`) zůstává zachováno.

## Changelog

- **2.0.1** – oprava čtení HTTP odpovědi (useknuté tělo stránky mohlo vést k `unavailable`); hlavičky běžného prohlížeče; podrobnější diagnostika chyb parsování
- **2.0.0** – kompletní přepis: config flow, koordinátor, přesné přepínání NT/VT, denní cache, CS/EN

## Licence

[MIT](LICENSE)
