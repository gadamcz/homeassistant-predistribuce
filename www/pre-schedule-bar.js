/**
 * PRE Schedule Bar — Lovelace karta pro integraci PRE Distribuce (HDO).
 *
 * Vykresluje rozvrh nízkého (NT) a vysokého (VT) tarifu pro dnešek a zítřek
 * z atributů `schedule_today` / `schedule_tomorrow` binary senzoru.
 *
 * Instalace: zkopíruj do `config/www/pre-schedule-bar.js` a zaregistruj
 * v Nastavení → Dashboardy → Zdroje jako `/local/pre-schedule-bar.js`
 * (typ: JavaScript modul).
 *
 * Konfigurace karty:
 *   type: custom:pre-schedule-bar
 *   entity: binary_sensor.hdo_501
 *   title: HDO – PRE distribuce   # nepovinné
 *   show_tomorrow: true           # nepovinné (výchozí true)
 *
 * Licence: MIT
 */

const NT_LABEL = "nízký tarif";
const VT_LABEL = "vysoký tarif";
const MINUTES_PER_PERCENT = 14.4; // 1440 min / 100 %

/**
 * Escapování všeho, co se vkládá do innerHTML. Hodnoty pocházejí z atributů
 * entity (tedy ze stránky PRE) a z konfigurace karty — ani jedno se nesmí
 * dostat do DOM neošetřené.
 */
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);
}

class PreScheduleBar extends HTMLElement {
  static getStubConfig(hass) {
    const entity = Object.keys(hass?.states || {}).find(
      (id) =>
        id.startsWith("binary_sensor.") &&
        hass.states[id].attributes.schedule_today,
    );
    return { type: "custom:pre-schedule-bar", entity: entity || "binary_sensor.hdo_501" };
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("Zadej 'entity' (binary_sensor s atributem schedule_today)");
    }
    if (!/^binary_sensor\./.test(config.entity)) {
      throw new Error("'entity' musí být binary_sensor integrace PRE Distribuce");
    }
    this._config = config;
    this._lastKey = null;
    this._draw();
  }

  connectedCallback() {
    // Posun značky „teď“ a případný přechod přes půlnoc.
    if (!this._timer) {
      this._timer = window.setInterval(() => this._draw(), 60 * 1000);
    }
    this._draw();
  }

  disconnectedCallback() {
    window.clearInterval(this._timer);
    this._timer = null;
  }

  set hass(hass) {
    this._hass = hass;
    const state = hass.states[this._config?.entity];
    const key = state ? `${state.state}|${state.last_updated}` : "missing";
    if (key !== this._lastKey) {
      this._lastKey = key;
      this._draw();
    }
  }

  _min(value) {
    const parts = String(value).split(":");
    const total = Number(parts[0]) * 60 + Number(parts[1]);
    return Number.isFinite(total) ? Math.min(Math.max(total, 0), 1440) : 0;
  }

  _end(value) {
    return value === "24:00" ? 1440 : this._min(value);
  }

  _fmt(minutes) {
    const hours = Math.floor(minutes / 60);
    const mins = minutes % 60;
    return mins ? `${hours} h ${mins} min` : `${hours} h`;
  }

  _barHtml(schedule, label, nowMinutes) {
    const segments = (Array.isArray(schedule) ? schedule : [])
      .map((item) => {
        const from = this._min(item.start);
        const to = this._end(item.end);
        if (!(to > from)) return "";
        const isNt = item.tariff === "NT";
        const title = `${esc(item.start)} – ${esc(item.end)}  ${isNt ? NT_LABEL : VT_LABEL}`;
        return (
          `<div class="seg ${isNt ? "nt" : "vt"}" style="left:${(from / MINUTES_PER_PERCENT).toFixed(3)}%;` +
          `width:${((to - from) / MINUTES_PER_PERCENT).toFixed(3)}%" title="${title}"></div>`
        );
      })
      .join("");

    let ticks = "";
    for (let hour = 0; hour <= 24; hour++) {
      const major = hour % 6 === 0;
      const left = (hour / 0.24).toFixed(3);
      ticks += `<div class="tick${major ? " major" : ""}" style="left:${left}%"></div>`;
      if (major) {
        ticks += `<div class="tlabel" style="left:${left}%">${hour}</div>`;
      }
    }

    // nowMinutes comes from the integration (Home Assistant's clock), so the
    // marker is right even when the browser sits in a different timezone.
    let marker = "";
    if (nowMinutes !== null) {
      const clamped = Math.min(Math.max(nowMinutes, 0), 1440);
      const clock =
        `${String(Math.floor(clamped / 60)).padStart(2, "0")}:` +
        `${String(clamped % 60).padStart(2, "0")}`;
      marker =
        `<div class="marker" style="left:${(clamped / MINUTES_PER_PERCENT).toFixed(3)}%"` +
        ` title="${esc(clock)}"></div>`;
    }

    const ntTotal = (Array.isArray(schedule) ? schedule : [])
      .filter((item) => item.tariff === "NT")
      .reduce((sum, item) => {
        const span = this._end(item.end) - this._min(item.start);
        return span > 0 ? sum + span : sum;
      }, 0);

    return `
      <div class="day">
        <div class="head">
          <span class="dlabel">${esc(label)}</span>
          <span class="total">${NT_LABEL} celkem: ${esc(this._fmt(ntTotal))}</span>
        </div>
        <div class="barwrap">
          <div class="bar">${segments}</div>
          ${marker}
        </div>
        <div class="ruler">${ticks}</div>
      </div>`;
  }

  _draw() {
    if (!this._hass || !this._config) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });

    const state = this._hass.states[this._config.entity];
    const title = this._config.title ?? "HDO – PRE distribuce";
    let body;

    if (!state) {
      body = `<div class="err">Entita ${esc(this._config.entity)} nenalezena</div>`;
    } else if (state.state === "unavailable" || state.state === "unknown") {
      body =
        `<div class="err">Data PRE nejsou momentálně dostupná` +
        ` (${esc(state.state)}).</div>`;
    } else {
      const today = state.attributes.schedule_today || [];
      const tomorrow = state.attributes.schedule_tomorrow || [];

      // Prefer the server's clock and date; fall back to the browser's for
      // older versions of the integration.
      const nowMinutes = Number.isFinite(state.attributes.now_minutes)
        ? state.attributes.now_minutes
        : new Date().getHours() * 60 + new Date().getMinutes();
      const todayDate = state.attributes.today_date
        ? new Date(`${state.attributes.today_date}T12:00:00`)
        : new Date();

      const fmt = (date) =>
        date.toLocaleDateString("cs-CZ", {
          weekday: "long",
          day: "numeric",
          month: "numeric",
        });

      body = today.length
        ? this._barHtml(today, fmt(todayDate), nowMinutes)
        : `<div class="err">Rozvrh na dnešek se nepodařilo načíst.</div>`;

      if (this._config.show_tomorrow !== false && tomorrow.length) {
        body += this._barHtml(
          tomorrow,
          fmt(new Date(todayDate.getTime() + 864e5)),
          null,
        );
      }

      const isNt = state.state === "on";
      const stale = state.attributes.data_stale
        ? ` <span class="stale" title="predistribuce.cz je nedostupná">(z cache)</span>`
        : "";
      body += `
        <div class="legend">
          <span><i class="sw nt"></i>Nízký tarif</span>
          <span><i class="sw vt"></i>Vysoký tarif</span>
          <span class="now">teď: <b>${isNt ? NT_LABEL : VT_LABEL}</b>${stale}</span>
        </div>`;
    }

    this.shadowRoot.innerHTML = `
      <style>
        .content { padding: 0 16px 16px; }
        .day { margin-top: 6px; }
        .head { display: flex; justify-content: space-between; align-items: baseline;
                font-size: 13px; margin: 10px 0 6px; }
        .dlabel { font-weight: 600; text-transform: capitalize;
                  color: var(--primary-text-color); }
        .total { color: var(--secondary-text-color); }
        .barwrap { position: relative; }
        .bar { position: relative; height: 30px; border-radius: 4px; overflow: hidden;
               background: var(--divider-color); }
        .seg { position: absolute; top: 0; height: 100%; }
        .seg.nt { background: #242F65; }
        .seg.vt { background: #9CACC5; }
        .marker { position: absolute; top: -4px; bottom: -4px; width: 0;
                  border-left: 2px solid #e53935; z-index: 5; }
        .ruler { position: relative; height: 18px; margin-top: 2px; }
        .tick { position: absolute; top: 0; width: 1px; height: 4px;
                background: var(--secondary-text-color); opacity: .5; }
        .tick.major { height: 7px; opacity: .9; }
        .tlabel { position: absolute; top: 8px; transform: translateX(-50%);
                  font-size: 10px; color: var(--secondary-text-color); }
        .legend { display: flex; gap: 18px; align-items: center; margin-top: 10px;
                  font-size: 13px; color: var(--primary-text-color); }
        .legend .now { margin-left: auto; }
        .sw { display: inline-block; width: 12px; height: 12px; border-radius: 2px;
              margin-right: 5px; vertical-align: -1px; }
        .sw.nt { background: #242F65; }
        .sw.vt { background: #9CACC5; }
        .err { color: var(--error-color); padding: 8px 0; }
        .stale { color: var(--warning-color, #ffa726); font-size: 12px; }
      </style>
      <ha-card header="${esc(title)}"><div class="content">${body}</div></ha-card>`;
  }

  getCardSize() {
    return 4;
  }
}

if (!customElements.get("pre-schedule-bar")) {
  customElements.define("pre-schedule-bar", PreScheduleBar);
}

window.customCards = window.customCards || [];
window.customCards.push({
  type: "pre-schedule-bar",
  name: "PRE Schedule Bar",
  description: "Rozvrh HDO (NT/VT) pro dnešek a zítřek, vykreslovaný lokálně",
  preview: false,
  documentationURL: "https://github.com/gadamcz/homeassistant-predistribuce",
});
