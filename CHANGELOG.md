# Changelog

Všechny podstatné změny v tomto projektu. Formát vychází z
[Keep a Changelog](https://keepachangelog.com/cs/1.1.0/), verzování ze
[Semantic Versioning](https://semver.org/lang/cs/).

## [Nezveřejněno]

## [2.1.1] — 2026-08-07

### Opraveno

- **Useknuté tělo HTTP odpovědi vedlo k `unavailable`.** Čtení přes
  `resp.content.read(n)` vrátí data, jakmile je něco k dispozici, takže se
  stránka PRE utrhla na prvním chunku (~14 kB z ~200 kB) a naparsovala se jako
  „žádný rozvrh nenalezen". Tělo se nově načítá po chuncích až do konce,
  s ponechaným limitem velikosti. Regresi hlídá
  `tests/test_http_client.py::TestBodyIsReadWhole`.
- URL v textech průvodce nastavením se nově vkládají přes
  `description_placeholders` — hassfest je v `strings.json` a překladech zakazuje
- Akce v CI aktualizovány na `actions/checkout@v6` a `actions/setup-python@v6`
  (Node.js 20 je pro GitHub Actions po konci podpory)

## [2.1.0] — 2026-08-07

Zpětně kompatibilní vydání: `unique_id` všech entit zůstávají, takže entity ID
i historie zůstávají zachované. Doporučuje se restart Home Assistantu.

### Přidáno

- Senzor **aktuálního tarifu** (`sensor.hdo_<povel>_tarif`, hodnoty `nt` / `vt`)
  — nahrazuje potřebu vlastního template senzoru
- **Lovelace karta `pre-schedule-bar`** je nově součástí repozitáře
  (`www/pre-schedule-bar.js`) — grafický rozvrh na dnešek i zítřek s hodinovou
  stupnicí, značkou aktuálního času a indikací dat z cache
- **Diagnostika ke stažení** (Nastavení → Zařízení a služby → ⋮ → Stáhnout
  diagnostiku) s rozvrhem, použitou strategií parsování a poslední chybou
- **Hlášení v panelu *Oprava*** po třech neúspěšných parsováních za sebou —
  uživatel se dozví, že PRE přestavěla web, a nemusí to hledat v protokolu
- **Záložní parser** z grafického pruhu `#component-hdo-dnes`; když zmizí
  tabulka časů spínání, integrace dál funguje aspoň pro dnešek
- Nové atributy binary senzoru: `now_minutes` a `today_date` (serverový čas
  pro kartu) a `data_stale` (indikace, že se servíruje cache)
- Vývojářská dokumentace [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), tento
  changelog, 95 testů, konfigurace `ruff` a CI (hassfest, HACS validate)

### Změněno

- **Stahuje se jen když je to potřeba.** Nový `_needs_fetch()` požadavek
  přeskočí, dokud cache pokrývá dnešek i zítřek. Výchozí interval je **60 min**
  (dřív 30) a rozsah 15–1440 min. Chybějící zítřejší rozvrh vynutí stažení
  teprve po 18:00, protože PRE ho ráno ještě nepublikuje.
- **Cílený refresh v 00:02** lokálního času, aby přechod na nový den vždy
  proběhl s čerstvými daty
- **Odvozené hodnoty se přepočítávají lokálně každou minutu** bez dotazu na
  server. Dřív byly `minutes_to_next_*` a poloha značky „teď" přesné jen
  v okamžik stažení, tedy až o půl hodiny pozadu.
- Objemné a minutově se měnící atributy jsou vyřazené z recorderu
  (`_unrecorded_attributes`), takže binary senzor zapisuje řádek jen při
  skutečném přepnutí NT/VT
- **Exponenciální backoff** při výpadku PRE (2, 5, 15, 30, 60 min) místo
  opakování v normálním intervalu
- Entity zůstávají dostupné, dokud platí rozvrh z cache — výpadek PRE už je
  neshodí do `unavailable`
- Rozvrh je interně klíčovaný kalendářním datem, takže přechod přes půlnoc
  proběhne bez jediného požadavku na síť
- Interval z voleb se zaokrouhluje do povoleného rozsahu, ne jen validuje

### Opraveno

- **Výpočty přes přechod letního času byly posunuté o hodinu.** Python u dvou
  `datetime` se shodným objektem `tzinfo` počítá v nástěnném čase, ne
  v absolutním; timeline je proto nově v UTC a do lokálního času se převádí
  až pro zobrazení.
- **Po půlnoci se do dalšího stažení zobrazoval včerejší rozvrh** — atribut
  `schedule_today` byl pevný seznam, ne odkaz na dnešní datum.
- **Nulově dlouhé okno nízkého tarifu** (`00:00 - 00:00`) udělalo z celého dne
  NT. V den bez spínání by to pustilo bojler 24 hodin v domnělém nízkém tarifu.
- Nesmyslné časy typu `21:75` se tiše překládaly na 22:15 místo zahození
- Neznámý `charset` v hlavičce odpovědi vyhodil neošetřenou `LookupError`
- Poškozená hlavička `Location` proletěla jako `ValueError` mimo ošetření
  chyb, takže se neuplatnila platná cache a entity šly do `unavailable`
- Zavřeno ~2minutové okno nedostupnosti o půlnoci ve dnech, kdy PRE zítřejší
  rozvrh nezveřejní

### Bezpečnost

- **Přesměrování se ověřuje před odesláním požadavku** (`allow_redirects=False`)
  — vynucené HTTPS a whitelist hostů, cizí server požadavek vůbec nedostane
- **Dotaz cíle přesměrování se zahazuje.** aiohttp parametry z `params`
  k dotazu cíle *přidává*, nepřepisuje je; `Location: ?povel=999` by odešlo
  jako `povel=999&povel=501` a PRE by odpověděla za cizí odběrné místo — tichá
  chyba dat, ne výpadek.
- Limit velikosti odpovědi se kontroluje nad dekomprimovaným streamem, takže
  chrání i proti gzip bombě; přidána kontrola `Content-Type`
- Vše interpolované do `html_values` i do Lovelace karty se escapuje
- Do hlášení v panelu *Oprava* se neposílá text z cizí stránky (popis se
  renderuje jako markdown), text z cizí stránky v protokolu je omezený délkou

## [2.0.1]

- Oprava čtení HTTP odpovědi (useknuté tělo stránky mohlo vést k `unavailable`)
- Hlavičky běžného prohlížeče, aby PRE vracela plné markup
- Podrobnější diagnostika chyb parsování

## [2.0.0]

Kompletní přepis od nuly (licence MIT), inspirovaný původní integrací
[slesinger/HomeAssistant-PREdistribuce](https://github.com/slesinger/HomeAssistant-PREdistribuce).

- Průvodce nastavením v UI (config flow) s číselníkem povelů načteným z webu PRE
- Koordinátor (`DataUpdateCoordinator`) místo blokujícího `requests` v entitě
- Přesné přepínání NT/VT v okamžik změny tarifu
- Denní cache, čeština i angličtina
- Automatický import staré YAML konfigurace

## [1.0.1] a starší

Původní integrace `slesinger/HomeAssistant-PREdistribuce` — YAML platforma,
synchronní scraping přes `requests` a `lxml`, HTML pruhu se přebíralo přímo
ze stránky PRE.

[Nezveřejněno]: https://github.com/gadamcz/homeassistant-predistribuce/compare/v2.1.1...HEAD
[2.1.1]: https://github.com/gadamcz/homeassistant-predistribuce/releases/tag/v2.1.1
[2.1.0]: https://github.com/gadamcz/homeassistant-predistribuce/releases/tag/v2.1.0
[2.0.1]: https://github.com/gadamcz/homeassistant-predistribuce
[2.0.0]: https://github.com/gadamcz/homeassistant-predistribuce
