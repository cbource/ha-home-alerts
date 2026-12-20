// Home Alerts sidebar page: what is wrong now, rules, missing important alerts, history.
// Every piece of text from Home Assistant is inserted with textContent, never as HTML.
const PRIORITY_COLOUR = {
  critical: "var(--error-color, #db4437)",
  urgent: "var(--warning-color, #ff9800)",
  normal: "var(--primary-color, #03a9f4)",
  info: "var(--secondary-text-color, #727272)",
};
const OUTCOME_WORDS = {
  sent: "Sent",
  sent_fallback: "Sent to phone (PC unreachable)",
  no_target: "Not delivered",
  held: "Held (quiet hours)",
  digest: "In daily summary",
  cooldown: "Skipped (cooldown)",
  disabled: "Skipped (rule off)",
  acknowledged: "Acknowledged",
};

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "text") node.textContent = value;
    else if (key === "onclick") node.addEventListener("click", value);
    else if (key === "style") node.style.cssText = value;
    else node.setAttribute(key, value);
  }
  for (const child of children) if (child) node.append(child);
  return node;
}

function when(iso) {
  const date = new Date(iso);
  return date.toLocaleString(undefined, {
    weekday: "short", hour: "2-digit", minute: "2-digit",
  });
}

function badge(priority) {
  return el("span", {
    class: "badge",
    text: priority,
    style: `background:${PRIORITY_COLOUR[priority] || PRIORITY_COLOUR.normal}`,
  });
}

class HomeAlertsPanel extends HTMLElement {
  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._load();
  }

  set narrow(value) {
    this._narrow = value;
  }

  connectedCallback() {
    this._timer = setInterval(() => this._load(), 15000);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  async _load() {
    if (!this._hass) return;
    try {
      this._data = await this._hass.callWS({ type: "home_alerts/overview" });
      this._error = null;
    } catch (err) {
      this._error = err.message || String(err);
    }
    this._render();
  }

  async _call(domain, service, data = {}) {
    try {
      await this._hass.callService(domain, service, data);
    } catch (err) {
      this._error = err.message || String(err);
    }
    setTimeout(() => this._load(), 500);
  }

  _navigate(path) {
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }

  _render() {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const root = this.shadowRoot;
    root.replaceChildren(el("style", { text: STYLE }));
    const page = el("div", { class: "page" });
    root.append(page);

    const header = el("div", { class: "header" },
      el("h1", { text: "Alerts" }),
      el("div", { class: "actions" },
        el("button", {
          text: "Add rule",
          onclick: () => this._navigate("/config/integrations/integration/home_alerts"),
        }),
        el("button", {
          class: "secondary",
          text: "Send test",
          onclick: () => this._call("home_alerts", "send", {
            title: "Home Alerts", message: "Test from the Alerts page", priority: "normal",
          }),
        }),
      ),
    );
    page.append(header);

    if (this._error) page.append(el("div", { class: "error", text: this._error }));
    const data = this._data;
    if (!data) return;
    if (!data.loaded) {
      page.append(el("p", { text: "Home Alerts is not set up yet." }));
      return;
    }

    // Status line.
    const watched = data.rules.reduce((sum, rule) => sum + rule.watched, 0);
    const status = el("div", { class: "status" },
      el("span", { text: `Watching ${watched} entities in ${data.rules.length} rules` }),
      el("span", { text: data.pc_in_use ? "PC in use: alerts go to the PC" : "PC not in use: alerts go to phones" }),
    );
    if (data.held) status.append(el("span", { text: `${data.held} held for quiet hours` }));
    if (data.digest_time) {
      status.append(el("span", { text: `${data.digest} in the ${data.digest_time} summary` }));
    }
    page.append(status);

    // What is wrong right now.
    const active = el("div", { class: "card" }, el("h2", { text: "Right now" }));
    if (!data.active.length) {
      active.append(el("p", { class: "muted", text: "Nothing needs attention." }));
    } else {
      const unacked = data.active.filter((a) => a.priority === "critical" && !a.acked);
      if (unacked.length) {
        active.append(el("button", {
          text: "Acknowledge all critical",
          onclick: () => this._call("home_alerts", "acknowledge"),
        }));
      }
      for (const alert of data.active) {
        const row = el("div", { class: "row" },
          badge(alert.priority),
          el("span", { class: "grow", text: `${alert.name} (${alert.rule})` }),
          el("span", { class: "muted", text: alert.acked ? "acknowledged" : (alert.notified ? "notified" : "known") }),
        );
        active.append(row);
      }
    }
    page.append(active);

    // Missing important alerts.
    if (data.uncovered_total) {
      const missing = el("div", { class: "card warn" },
        el("h2", { text: `Important alerts not set up (${data.uncovered_total})` }),
        el("p", { class: "muted", text: "Add rule → Scan my home adds these in one go." }),
      );
      for (const item of data.uncovered) {
        missing.append(el("div", { class: "row" },
          badge(item.priority),
          el("span", { class: "grow", text: `${item.name}: ${item.label}` }),
        ));
      }
      page.append(missing);
    }

    // Rules.
    const rules = el("div", { class: "card" }, el("h2", { text: "Rules" }));
    if (!data.rules.length) rules.append(el("p", { class: "muted", text: "No rules yet." }));
    for (const rule of data.rules) {
      const toggle = el("input", { type: "checkbox", title: "Enabled" });
      toggle.checked = rule.enabled;
      toggle.disabled = !rule.switch;
      toggle.addEventListener("change", () => this._call(
        "switch", toggle.checked ? "turn_on" : "turn_off", { entity_id: rule.switch },
      ));
      rules.append(el("div", { class: "row" },
        toggle,
        el("span", { class: "grow", text: rule.title }),
        el("span", { class: "muted", text: `${rule.watched} watched · ${rule.destinations.join(", ")}` }),
        badge(rule.priority),
      ));
    }
    page.append(rules);

    // History.
    const hist = el("div", { class: "card" }, el("h2", { text: "Recent" }));
    if (!data.history.length) hist.append(el("p", { class: "muted", text: "Nothing sent yet." }));
    for (const item of data.history) {
      hist.append(el("div", { class: "row" },
        el("span", { class: "time", text: when(item.time) }),
        el("span", { class: "grow", text: item.message ? `${item.title}: ${item.message}` : item.title }),
        el("span", { class: "muted", text: OUTCOME_WORDS[item.outcome] || item.outcome }),
      ));
    }
    page.append(hist);
  }
}

const STYLE = `
  :host { display:block; background:var(--primary-background-color); min-height:100vh; color:var(--primary-text-color); font-family:var(--paper-font-body1_-_font-family, sans-serif); }
  .page { max-width:900px; margin:0 auto; padding:16px; }
  .header { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }
  h1 { font-size:28px; font-weight:400; margin:8px 0; }
  h2 { font-size:18px; font-weight:500; margin:0 0 8px; }
  .actions { display:flex; gap:8px; }
  button { background:var(--primary-color); color:var(--text-primary-color, #fff); border:none; border-radius:18px; padding:8px 16px; font-size:14px; cursor:pointer; }
  button.secondary { background:transparent; color:var(--primary-color); border:1px solid var(--primary-color); }
  .status { display:flex; flex-wrap:wrap; gap:6px 18px; color:var(--secondary-text-color); margin:4px 0 16px; font-size:14px; }
  .card { background:var(--card-background-color); border-radius:12px; padding:16px; margin-bottom:16px; box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); }
  .card.warn { border-left:4px solid var(--warning-color, #ff9800); }
  .row { display:flex; align-items:center; gap:10px; padding:6px 0; border-top:1px solid var(--divider-color); font-size:14px; }
  .row:first-of-type { border-top:none; }
  .grow { flex:1; min-width:0; overflow-wrap:anywhere; }
  .muted { color:var(--secondary-text-color); font-size:13px; }
  .time { color:var(--secondary-text-color); font-size:13px; min-width:86px; }
  .badge { color:#fff; border-radius:10px; padding:1px 8px; font-size:12px; text-transform:capitalize; }
  .error { background:var(--error-color, #db4437); color:#fff; padding:8px 12px; border-radius:8px; margin-bottom:12px; }
  input[type=checkbox] { width:18px; height:18px; }
`;

customElements.define("home-alerts-panel", HomeAlertsPanel);
