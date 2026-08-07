# Architektura integrace PRE Distribuce (HDO)

Dokument pro toho, kdo chce integraci rozvíjet, opravit po změně webu PRE nebo z ní vyjít pro jinou distribuční společnost. Uživatelská dokumentace je v [README](../README.md).

Poznámka ke konvencím: **kód, docstringy a názvy jsou anglicky** (tak, aby projekt vypadal stejně jako integrace v jádře Home Assistantu), **dokumentace je česky**, protože integrace je použitelná jen v Česku.

---

## 1. Přehled

Integrace nemá k dispozici žádné API. Čte veřejnou HTML stránku

```
https://www.predistribuce.cz/cs/potrebuji-zaridit/zakaznici/stav-hdo/
    ?povel=501&den_od=7&mesic_od=8&rok_od=2026&den_do=8&mesic_do=8&rok_do=2026
```

a vytahuje z ní tabulku časů spínání nízkého tarifu. Klíčové rozhodnutí celého návrhu: **rozvrh je platný pro celé dny**. Z toho plyne, že se nemusí stahovat často — stačí ho jednou získat a dál z něj lokálně počítat.

```
                predistribuce.cz
                       │  HTTP GET (jednotky × denně)
                       ▼
┌──────────────────────────────────────────────────────────┐
│ pre_api.py                                               │
│   PreHdoApi._get()      ── ochrany: host, TLS, velikost, │
│                            content-type, redirecty       │
│   parse_schedules()     ── tabulka → intervaly (executor)│
│   build_local_html()    ── vlastní HTML, nic cizího      │
└──────────────────────────┬───────────────────────────────┘
                           │ list[{start, end, tariff}]
                           ▼
┌──────────────────────────────────────────────────────────┐
│ coordinator.py                                           │
│   PreHdoCoordinator     ── kdy stahovat, backoff, cache  │
│   HdoData               ── stav v paměti, dotazy na čas  │
│   TimelineInterval      ── absolutní hranice v UTC       │
└──────────────────────────┬───────────────────────────────┘
                           │ HdoData
              ┌────────────┴────────────┐
              ▼                         ▼
   binary_sensor.py              sensor.py
   PreHdoBinarySensor            PreHdoSensor × 5
              └────────────┬────────────┘
                           ▼
                     entity.py (PreHdoEntity)
                     — společné zařízení, availability
```

## 2. Soubory

| Soubor | Odpovědnost |
| --- | --- |
| `const.py` | Konstanty. Jediné místo, kde se ladí intervaly, backoff a validační regex. |
| `pre_api.py` | Vše, co se dotýká cizích dat: HTTP klient a parsery. **Nezná Home Assistant.** |
| `coordinator.py` | Plánování stahování, cache, časová logika. Zná HA, nezná entity. |
| `entity.py` | Základní třída entit — zařízení, atribuce, dostupnost. |
| `binary_sensor.py` | Jeden binary senzor + import starého YAML. |
| `sensor.py` | Pět senzorů popsaných deklarativně přes `SensorEntityDescription`. |
| `config_flow.py` | Průvodce nastavením a volby. |
| `diagnostics.py` | Výpis stavu ke stažení pro hlášení chyb. |
| `strings.json`, `translations/` | Texty. `strings.json` a `translations/en.json` musí být identické. |
| `icons.json` | Ikony podle `translation_key` entity. |

Hranice mezi `pre_api.py` a zbytkem je záměrná: parsery se dají testovat bez Home Assistantu (viz `tests/test_pre_api.py`) a případný přechod na jiný zdroj dat se odehraje jen v tomto souboru.

## 3. Tři hodiny, které integraci řídí

Nejdůležitější věc k pochopení. Nejsou to tři nezávislé smyčky náhodou — každá řeší jiný problém.

### 3.1 Síťová aktualizace

`DataUpdateCoordinator.update_interval`, výchozí **60 minut** (`DEFAULT_UPDATE_INTERVAL`), uživatelsky nastavitelné 15–1440.

Hodinový interval nedělá 24 požadavků denně — `_needs_fetch()` níže většinu cyklů zahodí, aniž by se dotkl sítě. Kompromis je zvolený tak, aby integrace zachytila změnu zítřejšího rozvrhu do hodiny.

Navíc `_schedule_daily_refresh()` naplánuje jednorázové stažení na **00:02 lokálního času**. To zaručuje, že hned po půlnoci je k dispozici čerstvý rozvrh na nový „dnešek" a nový „zítřek".

Před každým stažením se ptá `_needs_fetch()`, zda je požadavek vůbec potřeba:

```python
if data is None or data.stale:               → stáhnout
if data.fetched_at.date() != today:          → stáhnout (nový den)
if not data.has_day(today):                  → stáhnout
if po 18:00 a chybí zítřek:                  → stáhnout
if not data.covers(now):                     → stáhnout
jinak                                        → přeskočit, síť se nedotkne
```

Podmínka na zítřek platí až od 18:00 (`TOMORROW_REQUIRED_AFTER_HOUR`), protože PRE zítřejší rozvrh ráno ještě nepublikuje — kdyby se vyžadoval vždy, cache by se nikdy neuplatnila a optimalizace by byla mrtvá.

### 3.2 Hranice tarifu

`_schedule_boundary()` naplánuje jednorázový časovač přesně na okamžik nejbližší změny tarifu (`HdoData.next_boundary`), plus dvě vteřiny rezervy. Po jeho spuštění se aktualizují entity a naplánuje se další hranice.

Bez tohoto by se `binary_sensor` přepnul až při dalším stažení — tedy s klidně hodinovým zpožděním. Za den to je zhruba 26 spuštění.

### 3.3 Lokální přepočet

`async_track_time_interval` po **60 vteřinách** (`LOCAL_TICK_SECONDS`) zavolá `async_update_listeners()`. Nesahá na síť; jen se přepočítají hodnoty odvozené od `now()`: minuty do NT/VT, poloha červené značky, `now_minutes`.

Cena: entity zapisují stav každou minutu. Objemné a rychle se měnící atributy jsou proto v `_unrecorded_attributes` (binary senzor), takže se do databáze neukládá jejich obsah. Řádek stavu se ale zapíše i tak — README radí uživatelům, jak minutové senzory z recorderu vyloučit.

## 4. Práce s časem

Tady byla historicky nejošklivější chyba, takže pozor.

**Timeline je uložená v UTC.** Python u dvou `datetime` se **stejným objektem `tzinfo`** provádí aritmetiku v *nástěnném* čase, ne v absolutním:

```python
tz = ZoneInfo("Europe/Prague")
a = datetime(2026, 3, 29, 0, 0, tzinfo=tz)
b = datetime(2026, 3, 30, 0, 0, tzinfo=tz)
b - a  # timedelta(days=1)  ← ŠPATNĚ, ten den má 23 hodin
b.astimezone(UTC) - a.astimezone(UTC)  # timedelta(hours=23)  ← správně
```

Kdyby byla timeline v lokální zóně, `minutes_to()` by se na přelomu letního času spletlo o hodinu. Proto:

- `_local_dt(day, "HH:MM")` připojí nástěnný čas k lokální zóně **a hned převede na UTC**.
- Interně (`interval_at`, `_next_start_utc`, `minutes_to`, `covers`) se pracuje jen s UTC.
- Ven se převádí na lokální čas až v `next_start()` a v `render_html()`, protože dashboardy a šablony očekávají lokální čas.

`"24:00"` znamená půlnoc **následujícího** dne — na 25hodinovém dni tak vyjde správně 25 hodin, ne 24.

Testy `tests/test_coordinator_logic.py::TestLocalDt` a `tests/test_hardening.py::TestDstArithmeticIsAbsolute` to hlídají pro jarní i podzimní přechod.

## 5. Datový model

```python
@dataclass
class HdoData:
    fetched_at: datetime  # kdy se to stáhlo (lokální čas)
    days: dict[date, list[dict]]  # kalendářní datum → rozvrh dne
    timeline: list[TimelineInterval]  # sloučeno a seřazeno, v UTC
    strategy: str  # "table" | "bar" — který parser uspěl
    stale: bool  # True = servírujeme cache při výpadku
```

Klíčové je, že `days` je **klíčované datem, ne pojmem „dnes"/„zítra"**. Po půlnoci se z včerejšího „zítřka" automaticky stane „dnešek" bez jediného požadavku na síť — `schedule_for(now.date())` prostě sáhne na jiný klíč. Starší verze držela `schedule_today` jako pevný seznam a po půlnoci ukazovala včerejšek až do dalšího stažení.

Metody `HdoData` jsou čisté funkce času — dostanou `now` a nic si nepamatují. Díky tomu se dají testovat bez jakéhokoli mockování hodin.

## 6. Parsování

Dvě nezávislé strategie, zkoušené v tomto pořadí:

**1. `_parse_day_table` (primární).** Tabulka „Den / Nízký tarif" nese explicitní datum u každého řádku:

```html
<table class="table-full">
  <tr><td> <br>07.08. </td>
      <td> 00:00-02:00, 02:40-06:40, 07:20-11:00, … </td></tr>
</table>
```

Buňka s datem se pozná regexem `_DATE_RE`, časové rozsahy se vytáhnou `_TIME_RANGE_RE`. Protože je datum explicitní, nezáleží na pořadí řádků ani na tom, kolik dní stránka vrátí.

**2. `_parse_bar_markup` (záložní).** Grafický pruh `#component-hdo-dnes` se segmenty `hdont` / `hdovt` a časem v atributu `title`. Pokrývá jen zobrazený den. Používala ho původní integrace v1.

Obě strategie končí v `_complement_day()`, které z **oken nízkého tarifu** poskládá **souvislý den**: překryvy sloučí, mezery doplní jako VT, a výsledek vždy pokrývá `00:00`–`24:00` bez děr. Díky tomu má zbytek kódu jistotu, že rozvrh je souvislý, a nemusí řešit okrajové případy.

Když selžou obě strategie, vyletí `PreParseError` s diagnostikou (titulek stránky, počet řádků, velikost HTML, nalezené dny) — ta zpráva je to první, co potřebuješ, až se web PRE zase změní.

### Když PRE změní stránku

1. Stáhni si aktuální HTML a přidej ho jako fixture do `tests/fixtures/`.
2. Uprav `_parse_day_table` (nebo přidej třetí strategii do `parse_schedules`).
3. `tests/test_real_page.py` porovnává výsledek s tím, co reálně hlásila běžící instance — ten test drž aktuální, je to jediná vazba na realitu.
4. Zvyš `version` v `manifest.json`.

Parsery běží přes `hass.async_add_executor_job` — BeautifulSoup nad 200 kB stránkou by jinak blokoval event loop.

## 7. Ošetření chyb

| Situace | Chování |
| --- | --- |
| Síť / TLS / timeout / HTTP ≠ 200 | `PreConnectionError` |
| Neznámý charset v hlavičce | Tiché přepnutí na UTF-8 (`_decode`), nespadne |
| Odpověď > 3 MB | `PreConnectionError`, tělo se nedočte celé |
| Přesměrování mimo predistribuce.cz | `PreConnectionError` **před** odesláním požadavku |
| Stránka nemá rozvrh | `PreParseError` s diagnostikou |
| Chyba, ale cache pokrývá `now` | Vrátí se cache, `stale = True`, warning do logu |
| Chyba a cache nepokrývá `now` | `UpdateFailed` → entity `unavailable` |
| Chyba při prvním nastavení | `ConfigEntryNotReady` → HA opakuje setup vlastním backoffem |
| 3× po sobě chyba parsování | Založí se issue v panelu *Oprava* |

Backoff při selhání: `RETRY_BACKOFF_MINUTES = (2, 5, 15, 30, 60)`, poslední hodnota se opakuje. Interval se dočasně sníží na `min(nastavený, backoff)` a po úspěchu se vrátí zpátky.

`PreHdoEntity.available` záměrně **nesleduje** jen `last_update_success`, ale to, jestli je k dispozici rozvrh pokrývající aktuální okamžik. Výpadek PRE tak entity neshodí — data z cache jsou pořád správná.

## 8. Bezpečnost

Integrace nemá žádné přihlašovací údaje, ale zpracovává cizí HTML a část z něj se dostává do dashboardu. Řeší se tedy:

**Odchozí požadavky.** `validate_povel()` je jediný vstupní bod pro uživatelskou hodnotu v URL a pouští jen `^[A-Za-z0-9_]{1,10}$`. Ostatní parametry jsou `int` z objektu `date`. Přesměrování se **nesleduje automaticky** (`allow_redirects=False`) — každý další cíl projde přes `_assert_allowed()`, které vyžaduje HTTPS a host z `ALLOWED_HOSTS`, takže cizí server požadavek vůbec nedostane.

Druhý důvod pro ruční následování je zrádnější: aiohttp parametry z `params` k dotazu cíle přesměrování **přidává**, nepřepisuje je. `Location: /page?povel=999` by tedy odešlo jako `povel=999&povel=501` a server by odpověděl za cizí odběrné místo — tichá chyba dat, ne výpadek. Proto se dotaz cíle zahazuje a `params` je autoritativní. Hlídá to `test_http_client.py::TestRedirects::test_params_are_not_duplicated`.

**Velikost odpovědi.** Kontroluje se `Content-Length` i skutečně přečtená délka. Tělo se čte v `_read_capped()` po chuncích přes `iter_chunked()` a limit se hlídá průběžně — kontrola je nad už dekomprimovaným streamem, takže chrání i proti gzip bombě.

> Nepoužívej tu `resp.content.read(n)`. Vrátí data, jakmile je *něco* k dispozici, takže na chunkované odpovědi tiše usekne stránku na prvním chunku. Přesně tohle byla chyba ve 2.1.0: přišlo ~14 kB z ~200 kB, tabulka v nich nebyla a integrace spadla do `unavailable`. Hlídá to `tests/test_http_client.py::TestBodyIsReadWhole`.

**XSS.** `html_values` se sestavuje **lokálně** z už naparsovaných hodnot, nikdy se nepropouští cizí markup. Všechno interpolované navíc prochází `html.escape()`. Totéž v Lovelace kartě — každá interpolace do `innerHTML` je buď `esc()`, nebo číslo z `toFixed()`. Test `test_escapes_hostile_values` to hlídá.

**Logy a hlášení.** Text z cizí stránky se do zprávy dostane jen zkrácený (`title[:120]`, `last_error[:300]`). Do `translation_placeholders` hlášení v panelu *Oprava* se posílá **jen název výjimky**, protože popis hlášení se renderuje jako markdown a cizí text by tam mohl podstrčit odkaz.

**Diagnostika** neredaguje povel — není to tajemství (sdílí ho celá lokalita, je součástí každého entity ID) a při ladění parsování je to nejužitečnější údaj.

## 9. Rozšiřování

### Přidat senzor

Stačí položka v `SENSORS` v `sensor.py`:

```python
(
    PreHdoSensorDescription(
        key="nt_hours_today",
        translation_key="nt_hours_today",
        native_unit_of_measurement=UnitOfTime.HOURS,
        unique_suffix="nt-hours",  # nikdy už neměnit!
        value_fn=lambda data, now: _nt_hours(data.schedule_for(now.date())),
    ),
)
```

Plus název v `strings.json` a `translations/*.json` a ikona v `icons.json`.

> **`unique_suffix` je navždy.** Tvoří `unique_id` = `predistribuce-{suffix}-{povel}`. Jeho změna vytvoří novou entitu a uživatel přijde o historii a o všechna místa, kde ji má nakonfigurovanou. Proto je u minutového senzoru pořád `"timer"` — dědictví z verze 1.x.

### Přidat volbu do nastavení

1. Klíč a výchozí hodnota do `const.py`.
2. Pole do schématu v `PreDistribuceOptionsFlow.async_step_init`.
3. Popisek do `strings.json` a `translations/*.json`.
4. Čtení v `coordinator.py`. Změna voleb spustí `_async_update_listener` → reload celého entry, takže není potřeba nic řešit za běhu.

### Podpora více odběrných míst

Už funguje: každý povel je vlastní config entry s `unique_id = povel`, vlastním koordinátorem a vlastním zařízením. Duplicitu hlídá `_abort_if_unique_id_configured()`.

### Jiná distribuční společnost (ČEZ, EG.D)

Nejrozumnější je nový projekt, který převezme `coordinator.py` a `entity.py` beze změny a nahradí `pre_api.py`. Rozhraní mezi nimi je jediná funkce vracející `list[{"start": "HH:MM", "end": "HH:MM", "tariff": "NT"|"VT"}]` na den.

## 10. Testy

```bash
pytest -q      # 97 testů, ~1,5 s
```

| Soubor | Co ověřuje |
| --- | --- |
| `test_pre_api.py` | Parsery, validace povelu, escapování v `html_values` |
| `test_coordinator_logic.py` | Časová logika `HdoData`, DST, přechod přes půlnoc |
| `test_real_page.py` | Shoda se skutečnou stránkou PRE a s tím, co hlásila běžící instance |
| `test_http_client.py` | HTTP vrstva proti skutečnému lokálnímu serveru — přesměrování, limity |
| `test_hardening.py` | Regresní testy nálezů z bezpečnostního auditu |

Testy nespouštějí instanci Home Assistantu — pracují jen s čistými funkcemi. Je to o dva řády rychlejší a stačí to, protože veškerá netriviální logika je záměrně bez závislosti na `hass`. Výjimkou je `test_http_client.py`, který si postaví skutečný lokální aiohttp server: chování přesměrování a limitů odpovědi závisí na tom, co se opravdu děje na drátě, a mock by ho ochotně zfalšoval. Pokud přibude něco, co bez HA otestovat nejde, doporučuji `pytest-homeassistant-custom-component`.

Lokální zóna se v testech nastavuje přes `monkeypatch` na `dt_util.get_default_time_zone` — testy tedy dávají stejný výsledek bez ohledu na časové pásmo stroje.

## 11. Vydání nové verze

1. Zvyš `version` v `custom_components/predistribuce/manifest.json` (sémantické verzování).
2. Doplň changelog v README.
3. `git tag vX.Y.Z && git push --tags`, pak vytvoř GitHub Release — HACS nabízí aktualizaci podle tagů.
4. CI (`.github/workflows/validate.yml`) spustí hassfest, HACS validaci a testy.

`hacs.json` deklaruje minimální verzi HA (`homeassistant`) a zemi (`country`).
Zvyšuj `homeassistant` jen když se skutečně použije novější API. Klíč
`render_readme` ani `zip_release` tam nepatří — první už HACS nezná, druhý má
smysl jen se `filename` a zabaleným releasem. Dokumentaci pro uživatele HACS
bere z `README.md`; samostatný `info.md` proto v repozitáři není, aby
neexistovaly dva popisy, které se rozejdou.

Changelog se udržuje v [CHANGELOG.md](../CHANGELOG.md) ve formátu
[Keep a Changelog](https://keepachangelog.com/cs/1.1.0/). README na něj jen
odkazuje, aby existoval jediný zdroj pravdy.

## 12. Ikona a branding

Integrace **nemá vlastní obrázek** a ani ho mít nemá. Home Assistant hledá
ikonu podle domény na `https://brands.home-assistant.io/predistribuce/icon.png`,
což je build repozitáře [home-assistant/brands](https://github.com/home-assistant/brands).
Pro doménu `predistribuce` tam existuje `custom_integrations/predistribuce/`
s `icon.png` (256×256) a `icon@2x.png` (512×512) — tmavě modrá plocha PRE
s bílým logotypem a červeným akcentem.

Praktické důsledky:

- V manifestu není a nemá být žádný odkaz na obrázek.
- Změna ikony = pull request do repozitáře `brands`, ne commit sem.
- `dark_icon.png` neexistuje; tmavě modrá je čitelná i v tmavém tématu, takže
  to nevadí. Kdyby vadilo, do `brands` se přidává vedle `icon.png`.
- HACS validace kontroluje existenci brandu pro doménu, takže tenhle soubor je
  zároveň podmínkou průchodu CI.

Ikony **entit** jsou něco jiného — ty určuje `icons.json` podle
`translation_key` a jde o MDI ikony (`mdi:transmission-tower`, `mdi:flash`, …).
