// Home Alerts sidebar page.
// Tabs: Now, Recommended (install in one go), Rules, Activity.
// Every piece of text from Home Assistant is inserted with textContent, never as HTML.

const PRIORITY = {
  critical: { colour: "#e5484d", icon: "mdi:alert-octagon", word: "Critical" },
  urgent: { colour: "#f76b15", icon: "mdi:alert", word: "Urgent" },
  normal: { colour: "#3e63dd", icon: "mdi:bell", word: "Normal" },
  info: { colour: "#8b8d98", icon: "mdi:information-outline", word: "Info" },
};
const DESTINATION = {
  smart: ["mdi:auto-fix", "Smart"],
  phone: ["mdi:cellphone", "Phones"],
  pc: ["mdi:monitor", "PC"],
  in_app: ["mdi:home-assistant", "In HA"],
};
const OUTCOME = {
  sent: ["mdi:check-circle", "Delivered"],
  sent_fallback: ["mdi:cellphone-arrow-down", "Sent to phone (PC unreachable)"],
  no_target: ["mdi:close-circle", "Not delivered"],
  held: ["mdi:weather-night", "Held for quiet hours"],
  digest: ["mdi:text-box-outline", "Added to daily summary"],
  cooldown: ["mdi:timer-sand", "Skipped (cooldown)"],
  disabled: ["mdi:bell-off", "Skipped (rule off)"],
  acknowledged: ["mdi:hand-okay", "Acknowledged"],
};
const TABS = [
  ["now", "Now", "mdi:bell-ring-outline"],
  ["recommended", "Recommended", "mdi:star-four-points-outline"],
  ["rules", "Rules", "mdi:tune-variant"],
  ["automations", "Automations", "mdi:robot-outline"],
  ["activity", "Activity", "mdi:chart-timeline-variant"],
];
const TARGET_ICON = { phone: "mdi:cellphone", pc: "mdi:monitor", in_app: "mdi:home-assistant" };

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "text") node.textContent = value;
    else if (key === "onclick") node.addEventListener("click", value);
    else if (key === "style") node.style.cssText = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) if (child) node.append(child);
  return node;
}

function icon(name, extra = {}) {
  const node = document.createElement("ha-icon");
  node.setAttribute("icon", name);
  for (const [key, value] of Object.entries(extra)) node.setAttribute(key, value);
  return node;
}

function pill(priority) {
  const p = PRIORITY[priority] || PRIORITY.normal;
  return el("span", { class: "pill", text: p.word, style: `--c:${p.colour}` });
}

function fillName(message, name) {
  return (message || "").replaceAll("{name}", name || "").replace(/\{state\}\{unit\}|\{state\}/g, "…");
}

function timeOf(iso) {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

function dayLabel(iso) {
  const date = new Date(iso);
  const today = new Date();
  const yesterday = new Date(Date.now() - 86400000);
  if (date.toDateString() === today.toDateString()) return "Today";
  if (date.toDateString() === yesterday.toDateString()) return "Yesterday";
  return date.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" });
}

class HomeAlertsPanel extends HTMLElement {
  constructor() {
    super();
    this._tab = "now";
    this._selected = new Set();
    this._collapsed = new Set();
    this._recs = null;
    this._toast = null;
    this._expanded = new Set();
    this._autos = null;
    this._autoPrio = {};
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (this._menu) this._menu.hass = hass;
    if (first) this._load();
  }

  set narrow(value) {
    this._narrow = value;
    if (this._menu) this._menu.narrow = value;
  }

  connectedCallback() {
    this._timer = setInterval(() => {
      if (!["recommended", "automations"].includes(this._tab) && !this._flow && !this._info && !document.hidden) this._load();
    }, 15000);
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

  async _loadRecs() {
    this._recs = null;
    this._render();
    try {
      this._recs = await this._hass.callWS({ type: "home_alerts/recommendations" });
      this._selected = new Set();
      for (const group of this._recs.groups) if (group.default) this._selected.add(group.key);
      for (const cat of this._recs.categories) {
        for (const item of cat.items) if (item.default) this._selected.add(item.key);
      }
    } catch (err) {
      this._error = err.message || String(err);
    }
    this._render();
  }

  async _install() {
    const keys = [...this._selected];
    if (!keys.length) return;
    this._installing = true;
    this._render();
    try {
      const result = await this._hass.callWS({ type: "home_alerts/install", keys });
      this._flash(`Added ${result.rules} rule(s) and ${result.alerts} alert(s)`);
    } catch (err) {
      this._error = err.message || String(err);
    }
    this._installing = false;
    setTimeout(() => {
      this._load();
      this._loadRecs();
    }, 1500);
  }

  async _call(domain, service, data = {}, message = null) {
    try {
      await this._hass.callService(domain, service, data);
      if (message) this._flash(message);
    } catch (err) {
      this._error = err.message || String(err);
    }
    setTimeout(() => this._load(), 600);
  }

  _flash(text) {
    this._toast = text;
    this._render();
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => {
      this._toast = null;
      this._render();
    }, 3500);
  }

  _setTab(tab) {
    this._tab = tab;
    if (tab === "recommended" && !this._recs) this._loadRecs();
    if (tab === "automations") this._loadAutos();
    this._render();
    if (this._scroller) this._scroller.scrollTop = 0;
  }

  // ---------------------------------------------------------------- render

  _render() {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const scroll = this._scroller ? this._scroller.scrollTop : 0;
    const root = this.shadowRoot;
    root.replaceChildren(el("style", { text: STYLE }));

    const toolbar = el("div", { class: "toolbar" });
    if (this._narrow) {
      this._menu = document.createElement("ha-menu-button");
      this._menu.hass = this._hass;
      this._menu.narrow = this._narrow;
      toolbar.append(this._menu);
    }
    toolbar.append(el("div", { class: "toolbar-title", text: "Alerts" }));

    const page = el("div", { class: "page" });
    this._scroller = el("div", { class: "scroller" }, page);
    root.append(el("div", { class: "frame" }, toolbar, this._scroller));

    if (this._error) {
      page.append(el("div", { class: "error" }, icon("mdi:alert-circle"), el("span", { text: this._error })));
    }
    const data = this._data;
    if (!data) {
      page.append(el("div", { class: "loading", text: "Loading…" }));
      return;
    }
    if (!data.loaded) {
      page.append(el("div", { class: "empty" }, icon("mdi:bell-off-outline"),
        el("p", { text: "Home Alerts is not set up yet." })));
      return;
    }

    page.append(this._hero(data), this._tabs(data));
    const body = {
      now: () => this._now(data),
      recommended: () => this._recommended(),
      rules: () => this._rules(data),
      automations: () => this._automations(),
      activity: () => this._activity(data),
    }[this._tab]();
    page.append(body);
    if (this._tab === "recommended" && this._recs && this._selected.size) {
      root.append(this._installBar());
    }
    if (this._toast) root.append(el("div", { class: "toast", text: this._toast }));
    if (this._dialog) root.append(this._dialog);
    this._scroller.scrollTop = scroll;
  }

  _hero(data) {
    const critical = data.active.filter((a) => a.priority === "critical" && !a.acked);
    const active = data.active.length;
    let mood = "calm";
    let headline = "All quiet";
    let sub = "Nothing needs your attention.";
    if (critical.length) {
      mood = "critical";
      headline = critical.length === 1 ? "Critical alert waiting" : `${critical.length} critical alerts waiting`;
      sub = critical.map((a) => a.name).join(", ");
    } else if (active) {
      mood = "active";
      headline = active === 1 ? "1 thing needs attention" : `${active} things need attention`;
      sub = data.active.slice(0, 3).map((a) => a.name).join(", ");
    }

    let routeIcon = "mdi:cellphone";
    let route = "Alerts go to your phone";
    if (data.quiet) {
      routeIcon = "mdi:weather-night";
      route = "Quiet hours: only urgent and critical get through";
    } else if (data.has_pc && data.pc_in_use) {
      routeIcon = "mdi:monitor";
      route = "You're at your PC: alerts go there";
    }

    const today = data.stats.days[data.stats.days.length - 1];
    const sentToday = today ? today.critical + today.urgent + today.normal + today.info : 0;
    const watched = data.rules.reduce((sum, r) => sum + r.watched, 0);

    const bell = el("div", { class: `bell ${mood}` }, icon(mood === "calm" ? "mdi:shield-check" : "mdi:bell-ring"));
    const left = el("div", { class: "hero-text" },
      el("div", { class: "headline", text: headline }),
      el("div", { class: "sub", text: sub }),
      el("div", { class: "route" }, icon(routeIcon), el("span", { text: route })),
    );
    const actions = el("div", { class: "hero-actions" });
    if (critical.length) {
      actions.append(el("button", {
        class: "btn light",
        onclick: () => this._call("home_alerts", "acknowledge", {}, "Acknowledged"),
      }, icon("mdi:hand-okay"), el("span", { text: "Acknowledge" })));
    }
    actions.append(el("button", {
      class: "btn ghost",
      onclick: () => this._call("home_alerts", "send", {
        title: "Home Alerts", message: "Test from the Alerts page", priority: "normal",
      }, "Test sent"),
    }, icon("mdi:send"), el("span", { text: "Send test" })));

    const tiles = el("div", { class: "tiles" },
      this._tile(String(sentToday), "today"),
      this._tile(String(data.stats.total), "14 days"),
      this._tile(String(data.rules.length + (data.automations || []).length), "rules"),
      this._tile(String(watched), "watched"),
    );
    if (data.held) tiles.append(this._tile(String(data.held), "held"));
    if (data.digest_time) tiles.append(this._tile(String(data.digest), `for ${data.digest_time}`));

    return el("section", { class: `hero ${mood}` },
      el("div", { class: "hero-main" }, bell, left, actions), tiles);
  }

  _tile(value, label) {
    return el("div", { class: "tile" }, el("div", { class: "tile-value", text: value }),
      el("div", { class: "tile-label", text: label }));
  }

  _tabs(data) {
    const counts = {
      now: data.active.length,
      recommended: this._recs ? this._recs.groups.length
        + this._recs.categories.reduce((s, c) => s + c.items.length, 0) : null,
      rules: data.rules.length + (data.automations || []).length,
    };
    const bar = el("nav", { class: "tabs" });
    for (const [id, label, ic] of TABS) {
      const count = counts[id];
      bar.append(el("button", {
        class: `tab ${this._tab === id ? "on" : ""}`,
        onclick: () => this._setTab(id),
      }, icon(ic), el("span", { text: label }),
      count ? el("span", { class: "count", text: String(count) }) : null));
    }
    return bar;
  }

  // ------------------------------------------------------------------ now

  _now(data) {
    const wrap = el("div", { class: "stack" });
    if (!data.active.length) {
      wrap.append(el("div", { class: "empty card" },
        el("div", { class: "empty-art" }, icon("mdi:shield-home")),
        el("h3", { text: "Everything is fine" }),
        el("p", { text: "When something needs attention it shows up here, with a way to acknowledge it." }),
        el("button", { class: "btn", onclick: () => this._setTab("recommended") },
          icon("mdi:star-four-points-outline"), el("span", { text: "See recommended alerts" }))));
      return wrap;
    }
    const order = { critical: 0, urgent: 1, normal: 2, info: 3 };
    const sorted = [...data.active].sort((a, b) => order[a.priority] - order[b.priority]);
    for (const alert of sorted) {
      const p = PRIORITY[alert.priority] || PRIORITY.normal;
      const status = alert.acked ? "Acknowledged" : alert.notified ? "Notified" : "Known since start-up";
      const card = el("div", { class: "alert card", style: `--c:${p.colour}` },
        el("div", { class: "alert-icon" }, icon(p.icon)),
        el("div", { class: "alert-body" },
          el("div", { class: "alert-title", text: alert.name }),
          el("div", { class: "alert-meta" }, pill(alert.priority), el("span", { text: alert.rule }),
            el("span", { class: "dot", text: "·" }), el("span", { text: status }))),
      );
      if (alert.priority === "critical" && !alert.acked) {
        card.append(el("button", {
          class: "btn small",
          onclick: () => this._call("home_alerts", "acknowledge", { tag: alert.tag }, "Acknowledged"),
        }, el("span", { text: "Got it" })));
      }
      wrap.append(card);
    }
    return wrap;
  }

  // ---------------------------------------------------------- recommended

  _recommended() {
    const wrap = el("div", { class: "stack" });
    if (!this._recs) {
      wrap.append(el("div", { class: "loading", text: "Looking through your home…" }));
      return wrap;
    }
    const recs = this._recs;
    const total = recs.groups.length + recs.categories.reduce((s, c) => s + c.items.length, 0);
    if (!total) {
      wrap.append(el("div", { class: "empty card" },
        el("div", { class: "empty-art" }, icon("mdi:check-decagram")),
        el("h3", { text: "You're fully covered" }),
        el("p", { text: "Every alert Home Alerts knows about for your devices is set up or dismissed." })));
    } else {
      wrap.append(el("p", { class: "intro",
        text: "Alerts worth having, based on your devices. Important ones are ticked. Open any item to see exactly which device and sensor it uses, dismiss the ones you don't want, then install the rest in one go. Each category becomes one rule you can tune later." }));
    }

    if (recs.groups.length) {
      wrap.append(el("h2", { class: "section", text: "Whole-home rules" }));
      for (const group of recs.groups) wrap.append(this._groupCard(group));
    }

    for (const cat of recs.categories) {
      const chosen = cat.items.filter((i) => this._selected.has(i.key)).length;
      const collapsed = this._collapsed.has(cat.id);
      const all = chosen === cat.items.length;
      const head = el("div", { class: "cat-head" },
        el("button", { class: "cat-toggle", onclick: () => {
          if (collapsed) this._collapsed.delete(cat.id); else this._collapsed.add(cat.id);
          this._render();
        } }, icon(collapsed ? "mdi:chevron-right" : "mdi:chevron-down")),
        el("div", { class: "cat-icon" }, icon(cat.icon)),
        el("div", { class: "cat-title" }, el("span", { text: cat.title }),
          el("span", { class: "cat-count", text: `${chosen} of ${cat.items.length} selected` })),
        el("button", { class: "link", onclick: () => {
          for (const item of cat.items) {
            if (all) this._selected.delete(item.key); else this._selected.add(item.key);
          }
          this._render();
        }, text: all ? "Select none" : "Select all" }),
      );
      const card = el("div", { class: "card cat" }, head);
      if (!collapsed) for (const item of cat.items) card.append(this._itemRow(item));
      wrap.append(card);
    }

    if (recs.dismissed.length) {
      const open = this._showDismissed;
      const card = el("div", { class: "card cat" },
        el("div", { class: "cat-head" },
          el("button", { class: "cat-toggle", onclick: () => { this._showDismissed = !open; this._render(); } },
            icon(open ? "mdi:chevron-down" : "mdi:chevron-right")),
          el("div", { class: "cat-icon muted" }, icon("mdi:eye-off-outline")),
          el("div", { class: "cat-title" }, el("span", { text: "Dismissed" }),
            el("span", { class: "cat-count", text: `${recs.dismissed.length} hidden from the list` }))));
      if (open) {
        for (const item of recs.dismissed) {
          card.append(el("div", { class: "item" },
            el("div", { class: "box muted" }, icon(item.kind === "group" ? "mdi:home-group" : "mdi:eye-off-outline")),
            el("div", { class: "item-text" }, el("div", { class: "item-name", text: item.name }),
              el("div", { class: "item-label", text: item.subtitle || item.label })),
            el("button", { class: "link", text: "Restore", onclick: () => this._dismiss(item.key, false) })));
        }
      }
      wrap.append(card);
    }
    wrap.append(el("div", { class: "spacer" }));
    return wrap;
  }

  _detailGrid(d, extra = []) {
    const rows = [
      ["Device", d.device || "No device"],
      ["Model", d.model],
      ["Area", d.area || "No area"],
      ["Sensor", d.sensor],
      ["Entity", d.entity_id],
      ["Integration", d.integration],
      ["Now", d.state],
      ...extra,
    ].filter(([, v]) => v);
    return el("div", { class: "details" }, ...rows.map(([k, v]) =>
      el("div", { class: "detail" }, el("span", { class: "detail-k", text: k }),
        el("span", { class: `detail-v ${k === "Entity" ? "mono" : ""}`, text: String(v) }))));
  }

  _itemRow(item) {
    const on = this._selected.has(item.key);
    const open = this._expanded.has(item.key);
    const row = el("div", { class: `item ${on ? "on" : ""}`, onclick: () => this._toggle(item.key) },
      el("div", { class: "box" }, icon(on ? "mdi:checkbox-marked" : "mdi:checkbox-blank-outline")),
      el("div", { class: "item-text" }, el("div", { class: "item-name", text: item.name }),
        el("div", { class: "item-label", text: item.subtitle || item.label })),
      pill(item.priority),
      el("button", { class: "icon-btn", title: open ? "Hide details" : "Show details", onclick: (ev) => {
        ev.stopPropagation();
        if (open) this._expanded.delete(item.key); else this._expanded.add(item.key);
        this._render();
      } }, icon(open ? "mdi:chevron-up" : "mdi:information-outline")));
    if (!open) return row;
    return el("div", { class: "item-wrap" }, row,
      el("div", { class: "item-more" },
        this._detailGrid(item.details, [["Alerts when", item.when], ["Message", fillName(item.message, item.details.sensor)]]),
        el("div", { class: "row-end" },
          el("button", { class: "link", onclick: () => this._dismiss(item.key, true) },
            icon("mdi:eye-off-outline"), el("span", { text: "Dismiss" })))));
  }

  _groupCard(group) {
    const on = this._selected.has(group.key);
    const open = this._expanded.has(group.key);
    const card = el("div", { class: `card group-card ${on ? "on" : ""}` });
    card.append(el("div", { class: "group-top", onclick: () => this._toggle(group.key) },
      el("div", { class: "pick-icon" }, icon(group.icon)),
      el("div", { class: "item-text" },
        el("div", { class: "pick-title", text: group.title }),
        el("div", { class: "pick-desc", text: group.description }),
        el("div", { class: "pick-meta" }, pill(group.priority), el("span", { text: `${group.count} entities` }))),
      el("div", { class: "check" }, icon(on ? "mdi:check-circle" : "mdi:circle-outline"))));
    const bar = el("div", { class: "group-bar" },
      el("button", { class: "link", onclick: () => {
        if (open) this._expanded.delete(group.key); else this._expanded.add(group.key);
        this._render();
      } }, icon(open ? "mdi:chevron-up" : "mdi:format-list-bulleted"),
      el("span", { text: open ? "Hide what it covers" : `See the ${group.count} entities it covers` })),
      el("div", { class: "grow" }),
      el("button", { class: "link", onclick: () => this._dismiss(group.key, true) },
        icon("mdi:eye-off-outline"), el("span", { text: "Dismiss" })));
    card.append(bar);
    if (open) {
      const list = el("div", { class: "covers" });
      for (const ent of group.entities) {
        list.append(el("div", { class: "cover-row" },
          el("div", { class: "item-text" },
            el("div", { class: "item-name", text: ent.device || ent.sensor }),
            el("div", { class: "item-label mono", text: ent.entity_id })),
          el("div", { class: "cover-side" },
            el("span", { text: ent.area || "" }),
            el("span", { class: "cover-state", text: ent.state }))));
      }
      if (group.count > group.entities.length) {
        list.append(el("div", { class: "item-label", text: `…and ${group.count - group.entities.length} more` }));
      }
      card.append(list);
    }
    return card;
  }

  async _dismiss(key, dismissed) {
    try {
      await this._hass.callWS({ type: "home_alerts/dismiss", key, dismissed });
      this._selected.delete(key);
      this._flash(dismissed ? "Dismissed. Find it again at the bottom of the list." : "Restored");
    } catch (err) {
      this._error = err.message || String(err);
    }
    const recs = await this._hass.callWS({ type: "home_alerts/recommendations" }).catch(() => null);
    if (recs) this._recs = recs;
    this._render();
  }

  // ----------------------------------------------------------- automations

  async _loadAutos() {
    this._autos = null;
    this._render();
    try {
      this._autos = (await this._hass.callWS({ type: "home_alerts/automations" })).automations;
    } catch (err) {
      this._error = err.message || String(err);
      this._autos = [];
    }
    this._render();
  }

  async _convert(auto, undo = false, toRule = false) {
    const name = auto.name || auto.title;
    let question;
    if (undo) {
      question = auto.to_rule
        ? `Put "${name}" back the way it was? Its Home Alerts rule is deleted and the automation sends its notifications again.`
        : `Put "${name}" back the way it was?`;
    } else if (toRule) {
      question = [
        `Make "${name}" a Home Alerts rule?`,
        "Its trigger, message and priority move into a rule you can edit on this page (Rules tab).",
        auto.rule_keeps
          ? "Its other steps (speakers, screens, other people's phones…) stay in the automation, which stays on."
          : "Nothing else is left in the automation, so it is switched off.",
        ...(auto.rule_notes || []),
        "You can undo this.",
      ].join("\n\n");
    } else {
      question = `Route "${name}" through Home Alerts? The automation stays on and keeps doing everything it does now; only its notifications to your phones/PC are changed to go through Home Alerts (routing, priority, quiet hours, history). You can undo this.`;
    }
    if (!confirm(question)) return;
    this._busyAuto = auto.entity_id;
    this._render();
    try {
      const msg = undo
        ? { type: "home_alerts/undo", entity_id: auto.entity_id }
        : { type: "home_alerts/convert", entity_id: auto.entity_id, mode: toRule ? "rule" : "link",
            priority: this._autoPrio[auto.entity_id] || auto.priority };
      const result = await this._hass.callWS(msg);
      await this._hass.callApi("POST", `config/automation/config/${result.id}`, result.config);
      if (result.turn_off) await this._hass.callService("automation", "turn_off", { entity_id: auto.entity_id });
      if (result.turn_on) await this._hass.callService("automation", "turn_on", { entity_id: auto.entity_id });
      this._flash(undo ? "Automation restored" : toRule ? "Now a Home Alerts rule: edit it in Rules" : "Automation routed through Home Alerts");
      if (toRule || auto.to_rule) setTimeout(() => this._load(), 1500);
    } catch (err) {
      this._error = err.body?.message || err.message || String(err);
    }
    this._busyAuto = null;
    setTimeout(() => this._loadAutos(), 1200);
  }

  _automations() {
    const wrap = el("div", { class: "stack" });
    wrap.append(el("p", { class: "intro",
      text: "Automations that send notifications to your phones or PC. \"Make it a rule\" turns a simple one (a sensor changes, one message) into a Home Alerts rule you edit right here; whatever else it does (speakers, screens, other people's phones) stays in the automation. Automations with conditions or templates can be routed through Home Alerts instead: only their notification steps change, so they follow Smart routing, quiet hours and priorities, and you can edit those notifications here. You can undo either." }));
    if (!this._autos) {
      wrap.append(el("div", { class: "loading", text: "Scanning your automations…" }));
      return wrap;
    }
    if (!this._autos.length) {
      wrap.append(el("div", { class: "empty card" }, el("div", { class: "empty-art" }, icon("mdi:robot-happy-outline")),
        el("h3", { text: "Nothing to convert" }),
        el("p", { text: "None of your automations notify your phones or PC directly." })));
      return wrap;
    }
    for (const auto of this._autos) {
      const busy = this._busyAuto === auto.entity_id;
      const status = auto.to_rule ? ["Now a rule", "ok"] : auto.converted ? ["Routed", "ok"]
        : auto.editable ? ["Ready", "ready"] : ["YAML: edit by hand", "warn"];
      const lines = el("div", { class: "auto-lines" });
      if (auto.to_rule) {
        lines.append(el("div", { class: "auto-line" }, icon("mdi:tune-variant"),
          el("span", { text: "Its alert is a Home Alerts rule now: edit it here. Undo deletes the rule and puts the automation back." })));
      } else if (auto.rule_ready) {
        lines.append(el("div", { class: "auto-line" }, icon("mdi:auto-fix"),
          el("span", { text: "Can become a Home Alerts rule you edit on this page." })));
        for (const note of auto.rule_notes || []) {
          lines.append(el("div", { class: "auto-line muted" }, icon("mdi:information-outline"), el("span", { text: note })));
        }
      } else if (auto.editable && auto.rule_reason) {
        lines.append(el("div", { class: "auto-line muted" }, icon("mdi:information-outline"),
          el("span", { text: `Can't become a rule because ${auto.rule_reason}. It can be routed through Home Alerts instead.` })));
      }
      if (auto.converted && !auto.to_rule) {
        lines.append(el("div", { class: "auto-line" }, icon("mdi:tune-variant"),
          el("span", { text: "Sends through Home Alerts now. It's listed in the Rules tab, where you can see how it works." })));
      }
      if (!auto.converted && !auto.rule_ready) {
        lines.append(el("div", { class: "auto-line" }, icon("mdi:swap-horizontal"),
          el("span", { text: `${auto.replaced} notification step${auto.replaced === 1 ? "" : "s"} become${auto.replaced === 1 ? "s" : ""} ${auto.sends} Home Alerts alert${auto.sends === 1 ? "" : "s"}` })));
      }
      for (const svc of auto.kept) {
        lines.append(el("div", { class: "auto-line muted" }, icon("mdi:arrow-right-thin"),
          el("span", { text: `Still sends directly: ${svc}` })));
      }
      for (const note of auto.notes) {
        lines.append(el("div", { class: "auto-line warn" }, icon("mdi:alert-outline"), el("span", { text: note })));
      }
      const actions = el("div", { class: "auto-actions" });
      if (auto.id) {
        actions.append(el("button", { class: "link", onclick: () => {
          history.pushState(null, "", `/config/automation/edit/${auto.id}`);
          window.dispatchEvent(new CustomEvent("location-changed"));
        } }, icon("mdi:open-in-new"), el("span", { text: "Open" })));
      }
      actions.append(el("div", { class: "grow" }));
      if (auto.to_rule) {
        const rule = (this._data?.rules || []).find((r) => r.id === auto.rule_id);
        actions.append(el("button", { class: "btn small ghost-dark", disabled: busy, onclick: () => this._convert(auto, true) },
          icon("mdi:undo"), el("span", { text: busy ? "Working…" : "Undo" })));
        if (rule) {
          actions.append(el("button", { class: "btn small", onclick: () => this._openFlow(rule) },
            icon("mdi:pencil"), el("span", { text: "Edit rule" })));
        }
      } else if (auto.converted) {
        actions.append(el("button", { class: "btn small ghost-dark", disabled: busy, onclick: () => this._convert(auto, true) },
          icon("mdi:undo"), el("span", { text: busy ? "Working…" : "Undo" })));
        if (auto.rule_ready) {
          actions.append(el("button", { class: "btn small", disabled: busy, onclick: () => this._convert(auto, false, true) },
            icon("mdi:auto-fix"), el("span", { text: "Make it a rule" })));
        }
      } else if (auto.editable && auto.rule_ready) {
        actions.append(el("button", { class: "link", disabled: busy, onclick: () => this._convert(auto) },
          el("span", { text: "Route only" })),
          el("button", { class: "btn small", disabled: busy, onclick: () => this._convert(auto, false, true) },
            icon("mdi:auto-fix"), el("span", { text: busy ? "Working…" : "Make it a rule" })));
      } else if (auto.editable) {
        const select = el("select", { class: "select", title: "Priority" });
        for (const p of ["info", "normal", "urgent", "critical"]) {
          const opt = el("option", { value: p, text: PRIORITY[p].word });
          if ((this._autoPrio[auto.entity_id] || auto.priority) === p) opt.selected = true;
          select.append(opt);
        }
        select.addEventListener("change", () => { this._autoPrio[auto.entity_id] = select.value; });
        actions.append(select, el("button", { class: "btn small", disabled: busy, onclick: () => this._convert(auto) },
          icon("mdi:swap-horizontal"), el("span", { text: busy ? "Working…" : "Route through Home Alerts" })));
      }
      wrap.append(el("div", { class: `card auto ${auto.converted ? "done" : ""}` },
        el("div", { class: "auto-head" },
          el("div", { class: "rule-icon", style: `--c:${(PRIORITY[auto.priority] || PRIORITY.normal).colour}` },
            icon(auto.converted ? "mdi:check-bold" : "mdi:robot-outline")),
          el("div", { class: "item-text" },
            el("div", { class: "rule-title", text: auto.name }),
            el("div", { class: "item-label" }, el("span", { class: `status ${status[1]}`, text: status[0] }),
              el("span", { text: auto.enabled ? "" : " · turned off" }))),
          auto.converted ? null : pill(auto.priority)),
        lines, actions));
    }
    return wrap;
  }

  _toggle(key) {
    if (this._selected.has(key)) this._selected.delete(key); else this._selected.add(key);
    this._render();
  }

  _installBar() {
    const n = this._selected.size;
    return el("div", { class: "install-bar" },
      el("div", { class: "install-text" }, el("strong", { text: `${n} selected` }),
        el("span", { text: "Delivered with Smart routing; change anything later in Rules." })),
      el("button", { class: "link light", onclick: () => { this._selected.clear(); this._render(); }, text: "Clear" }),
      el("button", { class: "btn light", disabled: this._installing, onclick: () => this._install() },
        icon("mdi:download"), el("span", { text: this._installing ? "Installing…" : `Install ${n}` })));
  }

  // ---------------------------------------------------------------- rules

  _rules(data) {
    const wrap = el("div", { class: "stack" });
    const add = el("button", { class: "btn", onclick: () => this._openFlow() },
      icon("mdi:plus"), el("span", { text: "Add rule" }));
    wrap.append(el("div", { class: "row-end" }, add));
    const autos = data.automations || [];
    if (!data.rules.length && !autos.length) {
      wrap.append(el("div", { class: "empty card" }, el("div", { class: "empty-art" }, icon("mdi:tune-variant")),
        el("h3", { text: "No rules yet" }), el("p", { text: "Start with the Recommended tab." })));
      return wrap;
    }
    const cats = data.categories || [];
    const catOf = Object.fromEntries(cats.map((c) => [c.id, c]));
    const inCat = (item, id) => (catOf[item.category] ? item.category : "other") === id;
    for (const cat of cats) {
      const rules = data.rules.filter((r) => inCat(r, cat.id));
      const linked = autos.filter((a) => inCat(a, cat.id));
      if (!rules.length && !linked.length) continue;
      const counts = [];
      if (rules.length) counts.push(`${rules.length} rule${rules.length === 1 ? "" : "s"}`);
      if (linked.length) counts.push(`${linked.length} automation${linked.length === 1 ? "" : "s"}`);
      wrap.append(el("div", { class: "cat-section" },
        el("div", { class: "cat-icon" }, icon(cat.icon)),
        el("h2", { class: "section flat", text: cat.title }),
        el("span", { class: "cat-count", text: counts.join(" · ") })));
      const grid = el("div", { class: "grid" });
      for (const rule of rules) grid.append(this._ruleCard(rule, cat));
      for (const auto of linked) grid.append(this._autoCard(auto));
      wrap.append(grid);
    }
    return wrap;
  }

  _autoCard(auto) {
    const p = PRIORITY[auto.priority] || PRIORITY.normal;
    const toggle = el("button", {
      class: `switch ${auto.enabled ? "on" : ""}`,
      title: auto.enabled ? "Turn the automation off" : "Turn the automation on",
      onclick: () => this._call("automation", auto.enabled ? "turn_off" : "turn_on", { entity_id: auto.entity_id }),
    }, el("span", { class: "knob" }));
    const chips = el("div", { class: "chips" }, el("span", { class: "chip auto-chip" }, icon("mdi:robot-outline"), el("span", { text: "Automation" })));
    for (const dest of auto.destinations) {
      const [ic, word] = DESTINATION[dest] || ["mdi:bell", dest];
      chips.append(el("span", { class: "chip" }, icon(ic), el("span", { text: word })));
    }
    return el("div", { class: `rule card ${auto.enabled ? "" : "off"}`, style: `--c:${p.colour}` },
      el("div", { class: "rule-top" },
        el("div", { class: "rule-icon" }, icon("mdi:robot-outline")),
        el("div", { class: "rule-actions" },
          el("button", { class: "icon-btn", title: "How it works", onclick: () => this._openAutoInfo(auto) }, icon("mdi:information-outline")),
          el("button", { class: "icon-btn", title: "Edit its notification", disabled: !auto.id, onclick: () => this._openSends(auto) }, icon("mdi:pencil")),
          toggle)),
      el("button", { class: "rule-title as-link", text: auto.title, onclick: () => this._openAutoInfo(auto) }),
      el("div", { class: "rule-meta" }, pill(auto.priority),
        el("span", { text: auto.triggers[0] || "" })),
      chips);
  }

  _openAutomation(auto) {
    if (!auto.id) return;
    this._closeInfo();
    history.pushState(null, "", `/config/automation/edit/${auto.id}`);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }

  _openAutoInfo(auto) {
    this._info = { auto };
    this._dialog = el("div", { class: "overlay", onclick: (ev) => { if (ev.target === this._dialog) this._closeInfo(); } });
    this._drawAutoInfo();
    this._render();
  }

  _drawAutoInfo() {
    const auto = this._info?.auto;
    if (!auto || !this._dialog) return;
    const cats = this._data.categories || [];
    const body = el("div", { class: "dlg-body" });
    const select = el("select", { class: "select", title: "Category" });
    select.append(el("option", { value: "", text: "Category: automatic" }));
    for (const c of cats) {
      const opt = el("option", { value: c.id, text: c.title });
      if (auto.category_chosen && auto.category === c.id) opt.selected = true;
      select.append(opt);
    }
    select.addEventListener("change", async () => {
      try {
        await this._hass.callWS({ type: "home_alerts/automation_category", entity_id: auto.entity_id, category: select.value || null });
        this._flash("Category saved");
      } catch (err) {
        this._error = err.message || String(err);
      }
      this._load();
    });
    body.append(el("div", { class: "info-meta" },
      el("span", { class: "chip auto-chip" }, icon("mdi:robot-outline"), el("span", { text: "Automation" })),
      pill(auto.priority),
      el("span", { class: "chip" }, el("span", { text: auto.enabled ? "On" : "Off" })), select));
    body.append(el("p", { class: "dlg-desc",
      text: "This is a Home Assistant automation that sends its notification through Home Alerts, so it follows Smart routing, priorities and quiet hours. Its triggers and other steps are edited in the automation editor. Keep it on: turning it off stops the whole automation, not just the notification." }));
    if (auto.description) body.append(el("p", { class: "dlg-desc", text: auto.description }));
    body.append(el("h2", { class: "section", text: "Runs when" }));
    const when = el("ul", { class: "logic" });
    for (const t of auto.triggers) when.append(el("li", { text: t }));
    if (!auto.triggers.length) when.append(el("li", { text: "Only when started by hand or by another automation" }));
    body.append(when);
    body.append(el("h2", { class: "section", text: `Sends (${auto.sends.length})` }));
    const sends = el("div", { class: "card watch" });
    for (const send of auto.sends) {
      sends.append(el("div", { class: "watch-row" },
        el("div", { class: "item-text" },
          el("div", { class: "item-name", text: send.title || auto.title }),
          el("div", { class: "item-label", text: send.message }),
          el("div", { class: "item-label", text: `To: ${send.destinations.map((d) => (DESTINATION[d] || [null, d])[1]).join(", ")}` })),
        pill(send.priority)));
    }
    body.append(sends);
    if (auto.last_triggered) {
      body.append(el("p", { class: "item-label", text: `Last ran ${new Date(auto.last_triggered).toLocaleString()}` }));
    }
    if (auto.rule_ready) {
      body.append(el("p", { class: "dlg-desc", text: "This one is simple enough to become a Home Alerts rule: \"Make it a rule\" moves its trigger and message into a rule you edit on this page." }));
    } else if (auto.rule_reason) {
      body.append(el("p", { class: "item-label", text: `It stays an automation because ${auto.rule_reason}. You can still edit its notification here.` }));
    }
    const footer = el("div", { class: "dlg-foot" });
    if (auto.converted) {
      footer.append(el("button", { class: "link danger", onclick: async () => {
        const target = { ...auto, name: auto.title };
        this._closeInfo();
        await this._convert(target, true);
        setTimeout(() => this._load(), 1500);
      } }, icon("mdi:undo"), el("span", { text: "Undo conversion" })));
    }
    footer.append(el("div", { class: "grow" }),
      el("button", { class: "btn ghost-dark", disabled: !auto.id, onclick: () => this._openAutomation(auto) },
        icon("mdi:open-in-new"), el("span", { text: "Automation editor" })),
      el("button", { class: "btn ghost-dark", disabled: !auto.id, onclick: () => { this._closeInfo(); this._openSends(auto); } },
        icon("mdi:pencil"), el("span", { text: "Edit notification" })));
    if (auto.rule_ready) {
      footer.append(el("button", { class: "btn", onclick: async () => {
        const target = { ...auto, name: auto.title };
        this._closeInfo();
        await this._convert(target, false, true);
      } }, icon("mdi:auto-fix"), el("span", { text: "Make it a rule" })));
    }
    this._dialog.replaceChildren(el("div", { class: "dialog wide", role: "dialog", "aria-modal": "true" },
      el("div", { class: "dlg-head" },
        el("div", { class: "dlg-title", text: auto.title }),
        el("button", { class: "icon-btn", title: "Close", onclick: () => this._closeInfo() }, icon("mdi:close"))),
      body, footer));
  }

  _openSends(auto) {
    this._info = { auto, sends: auto.sends.map((x) => ({ ...x, destinations: [...x.destinations] })) };
    this._dialog = el("div", { class: "overlay", onclick: (ev) => { if (ev.target === this._dialog) this._closeInfo(); } });
    this._drawSends();
    this._render();
  }

  _drawSends() {
    const info = this._info;
    if (!info?.sends || !this._dialog) return;
    const body = el("div", { class: "dlg-body" });
    body.append(el("p", { class: "dlg-desc",
      text: "The notification this automation sends through Home Alerts. Its triggers and other steps stay as they are; change those in the automation editor." }));
    info.sends.forEach((send, i) => {
      const box = el("div", { class: "card send-edit" });
      if (info.sends.length > 1) box.append(el("div", { class: "item-label", text: `Notification ${i + 1}` }));
      const title = el("input", { class: "text-input", value: send.title, placeholder: info.auto.title });
      title.addEventListener("input", () => { send.title = title.value; });
      const message = el("textarea", { class: "text-input", rows: "3" });
      message.value = send.message;
      message.addEventListener("input", () => { send.message = message.value; });
      const prio = el("select", { class: "select" });
      for (const p of ["info", "normal", "urgent", "critical"]) {
        const opt = el("option", { value: p, text: PRIORITY[p].word });
        if (send.priority === p) opt.selected = true;
        prio.append(opt);
      }
      prio.addEventListener("change", () => { send.priority = prio.value; });
      const dests = el("div", { class: "chips" });
      for (const [key, [ic, word]] of Object.entries(DESTINATION)) {
        const on = send.destinations.includes(key);
        dests.append(el("button", { class: `chip pick ${on ? "on" : ""}`, onclick: () => {
          send.destinations = on ? send.destinations.filter((d) => d !== key) : [...send.destinations, key];
          this._drawSends();
        } }, icon(ic), el("span", { text: word })));
      }
      const templated = /\{[{%]/.test(send.message + send.title);
      box.append(
        el("label", { class: "field" }, el("span", { text: "Title" }), title),
        el("label", { class: "field" }, el("span", { text: "Message" }), message),
        templated ? el("div", { class: "item-label", text: "Uses a template ({{ … }}): it is filled in when the automation runs." }) : null,
        el("div", { class: "field" }, el("span", { text: "Priority" }), prio),
        el("div", { class: "field" }, el("span", { text: "Send to" }), dests));
      body.append(box);
    });
    if (info.error) body.append(el("div", { class: "error", text: info.error }));
    const valid = info.sends.every((x) => x.message.trim() && x.destinations.length);
    const footer = el("div", { class: "dlg-foot" }, el("div", { class: "grow" }),
      el("button", { class: "btn ghost-dark", onclick: () => this._closeInfo() }, el("span", { text: "Cancel" })),
      el("button", { class: "btn", disabled: !valid || info.saving, onclick: () => this._saveSends() },
        icon("mdi:content-save"), el("span", { text: info.saving ? "Saving…" : "Save" })));
    this._dialog.replaceChildren(el("div", { class: "dialog wide", role: "dialog", "aria-modal": "true" },
      el("div", { class: "dlg-head" },
        el("div", { class: "dlg-title", text: `Notification: ${info.auto.title}` }),
        el("button", { class: "icon-btn", title: "Close", onclick: () => this._closeInfo() }, icon("mdi:close"))),
      body, footer));
  }

  async _saveSends() {
    const info = this._info;
    info.saving = true;
    info.error = null;
    this._drawSends();
    try {
      const result = await this._hass.callWS({ type: "home_alerts/edit_sends", entity_id: info.auto.entity_id, sends: info.sends });
      await this._hass.callApi("POST", `config/automation/config/${result.id}`, result.config);
      this._closeInfo();
      this._flash("Notification saved");
      setTimeout(() => this._load(), 1200);
    } catch (err) {
      info.saving = false;
      info.error = err.body?.message || err.message || String(err);
      this._drawSends();
    }
  }

  _ruleCard(rule, cat) {
    const p = PRIORITY[rule.priority] || PRIORITY.normal;
    const toggle = el("button", {
      class: `switch ${rule.enabled ? "on" : ""}`,
      title: rule.enabled ? "Turn off" : "Turn on",
      disabled: !rule.switch,
      onclick: () => this._call("switch", rule.enabled ? "turn_off" : "turn_on", { entity_id: rule.switch }),
    }, el("span", { class: "knob" }));
    const chips = el("div", { class: "chips" });
    for (const dest of rule.destinations) {
      const [ic, word] = DESTINATION[dest] || ["mdi:bell", dest];
      chips.append(el("span", { class: "chip" }, icon(ic), el("span", { text: word })));
    }
    return el("div", { class: `rule card ${rule.enabled ? "" : "off"}`, style: `--c:${p.colour}` },
      el("div", { class: "rule-top" },
        el("div", { class: "rule-icon" }, icon(rule.group ? "mdi:home-group" : cat.icon)),
        el("div", { class: "rule-actions" },
          el("button", { class: "icon-btn", title: "How it works", onclick: () => this._openInfo(rule) }, icon("mdi:information-outline")),
          el("button", { class: "icon-btn", title: "Edit", onclick: () => this._openFlow(rule) }, icon("mdi:pencil")),
          toggle)),
      el("button", { class: "rule-title as-link", text: rule.title, onclick: () => this._openInfo(rule) }),
      el("div", { class: "rule-meta" }, pill(rule.priority),
        el("span", { text: `${rule.watched} watched` })),
      chips);
  }

  // ------------------------------------------------------------- rule info

  async _openInfo(rule) {
    this._info = { rule, data: null, error: null };
    this._dialog = el("div", { class: "overlay", onclick: (ev) => { if (ev.target === this._dialog) this._closeInfo(); } });
    this._drawInfo();
    this._render();
    try {
      this._info.data = await this._hass.callWS({ type: "home_alerts/rule", rule_id: rule.id });
    } catch (err) {
      if (this._info) this._info.error = err.message || String(err);
    }
    this._drawInfo();
  }

  async _member(rule, entity, include) {
    try {
      await this._hass.callWS({ type: "home_alerts/group_member", rule_id: rule.id, entity_id: entity.entity_id, include });
      this._flash(include ? `${entity.where} added back` : `${entity.where} removed from this rule`);
    } catch (err) {
      if (this._info) this._info.error = err.message || String(err);
    }
    // The rule reloads after the change; read it again once it is back.
    setTimeout(async () => {
      if (!this._info || !this._info.rule) return;
      try {
        this._info.data = await this._hass.callWS({ type: "home_alerts/rule", rule_id: rule.id });
      } catch (err) {
        this._info.error = err.message || String(err);
      }
      this._drawInfo();
      this._load();
    }, 1200);
  }

  _closeInfo() {
    this._info = null;
    this._dialog = null;
    this._render();
  }

  _drawInfo() {
    const info = this._info;
    if (!info || !this._dialog) return;
    const d = info.data;
    const body = el("div", { class: "dlg-body" });
    if (info.error) body.append(el("div", { class: "error" }, icon("mdi:alert-circle"), el("span", { text: info.error })));
    if (!d && !info.error) body.append(el("div", { class: "loading", text: "Loading…" }));
    if (d) {
      body.append(el("div", { class: "info-meta" },
        el("span", { class: "chip" }, el("span", { text: d.category_title })), pill(d.priority),
        el("span", { class: "chip" }, el("span", { text: d.enabled ? "On" : "Off" }))));
      body.append(el("h2", { class: "section", text: "How it works" }));
      const list = el("ul", { class: "logic" });
      for (const line of d.summary) list.append(el("li", { text: line }));
      body.append(list);
      body.append(el("h2", { class: "section", text: `What it watches (${d.count})` }));
      const STATUS = { ok: ["OK", "ok"], waiting: ["Waiting for the delay", "warn"], alerting: ["Alerting now", "bad"], acknowledged: ["Acknowledged", "warn"] };
      const watch = el("div", { class: "card watch" });
      for (const c of d.checks) {
        const [word, cls] = STATUS[c.status] || STATUS.ok;
        watch.append(el("div", { class: "watch-row" },
          el("span", { class: `dot-status ${cls}`, title: word }),
          el("div", { class: "item-text" },
            el("div", { class: "item-name", text: `${c.label} · ${c.where}` }),
            el("div", { class: "item-label", text: `Alerts when ${c.sensor} ${c.when}` }),
            el("div", { class: "item-label mono", text: c.entity_id }),
            c.message ? el("div", { class: "item-label", text: `Message: ${fillName(c.message, c.sensor)}` }) : null),
          el("div", { class: "cover-side" }, pill(c.priority),
            el("span", { class: "cover-state", text: c.state }),
            el("span", { text: c.added ? `${word} · added by you` : word }),
            d.group ? el("button", { class: "link danger small-link", title: "Stop watching this entity",
              onclick: () => this._member(d, c, false) }, icon("mdi:minus-circle-outline"), el("span", { text: "Remove" })) : null)));
      }
      if (d.count > d.checks.length) watch.append(el("div", { class: "item-label pad", text: `…and ${d.count - d.checks.length} more` }));
      body.append(watch);
      if (d.group) {
        body.append(el("div", { class: "row-end" },
          el("button", { class: "btn small ghost-dark", onclick: () => { const rule = info.rule; this._closeInfo(); this._openFlow(rule); } },
            icon("mdi:plus"), el("span", { text: "Add entities or change filters" }))));
        if (d.excluded.length) {
          body.append(el("h2", { class: "section", text: `Removed (${d.excluded.length})` }));
          const removed = el("div", { class: "card watch" });
          for (const c of d.excluded) {
            removed.append(el("div", { class: "watch-row" },
              el("div", { class: "item-text" },
                el("div", { class: "item-name", text: c.where }),
                el("div", { class: "item-label mono", text: c.entity_id })),
              el("button", { class: "link", onclick: () => this._member(d, c, true) },
                icon("mdi:plus-circle-outline"), el("span", { text: "Add back" }))));
          }
          body.append(removed);
        }
      }
    }
    const footer = el("div", { class: "dlg-foot" }, el("div", { class: "grow" }),
      el("button", { class: "btn ghost-dark", onclick: () => this._closeInfo() }, el("span", { text: "Close" })),
      el("button", { class: "btn", onclick: () => { const rule = info.rule; this._closeInfo(); this._openFlow(rule); } },
        icon("mdi:pencil"), el("span", { text: "Edit" })));
    this._dialog.replaceChildren(el("div", { class: "dialog wide", role: "dialog", "aria-modal": "true" },
      el("div", { class: "dlg-head" },
        el("div", { class: "dlg-title", text: info.rule.title }),
        el("button", { class: "icon-btn", title: "Close", onclick: () => this._closeInfo() }, icon("mdi:close"))),
      body, footer));
  }

  // ------------------------------------------------------------ rule popup
  // Drives Home Assistant's own rule wizard (config subentry flow) in a popup,
  // rendered with HA's ha-form so selectors look native.

  async _ensureForm() {
    if (customElements.get("ha-form")) return true;
    try {
      const helpers = await window.loadCardHelpers();
      const card = await helpers.createCardElement({ type: "entities", entities: [] });
      await card.constructor.getConfigElement();
      await Promise.race([customElements.whenDefined("ha-form"), new Promise((r) => setTimeout(r, 5000))]);
    } catch (err) {
      // fall through
    }
    return Boolean(customElements.get("ha-form"));
  }

  async _openFlow(rule = null) {
    this._flow = { rule, step: null, data: {}, busy: true, error: null };
    this._dialog = el("div", { class: "overlay", onclick: (ev) => { if (ev.target === this._dialog) this._closeFlow(); } });
    this._drawFlow();
    this._render();
    try {
      const [ok, localize] = await Promise.all([
        this._ensureForm(),
        this._hass.loadBackendTranslation("config_subentries", "home_alerts"),
      ]);
      await this._hass.loadBackendTranslation("selector", "home_alerts");
      this._localize = this._hass.localize || localize;
      if (!ok) throw new Error("The form component did not load. Open Settings → Devices & services → Home Alerts instead.");
      const body = { handler: [this._data.entry_id, "rule"], show_advanced_options: false };
      if (rule) body.subentry_id = rule.id;
      this._setStep(await this._hass.callApi("POST", "config/config_entries/subentries/flow", body));
    } catch (err) {
      this._flow.busy = false;
      this._flow.error = err.body?.message || err.message || String(err);
      this._drawFlow();
    }
  }

  _t(path) {
    const key = `component.home_alerts.config_subentries.rule.${path}`;
    const text = this._localize ? this._localize(key) : "";
    return text && text !== key ? text : "";
  }

  _fill(text, placeholders) {
    return (text || "").replace(/\{(\w+)\}/g, (m, k) => (placeholders && k in placeholders ? placeholders[k] : m))
      .replace(/\*\*/g, "");
  }

  _setStep(step) {
    const flow = this._flow;
    if (!flow) return;
    flow.busy = false;
    flow.step = step;
    flow.error = null;
    if (step.type === "form") {
      const data = {};
      for (const field of step.data_schema || []) {
        const suggested = field.description?.suggested_value;
        if (suggested !== undefined) data[field.name] = suggested;
        else if (field.default !== undefined) data[field.name] = field.default;
      }
      flow.data = data;
    }
    if (step.type === "create_entry" || step.type === "abort") {
      const done = step.type === "create_entry" || step.reason === "reconfigure_successful";
      const message = this._fill(this._t(`abort.${step.reason}`), step.description_placeholders);
      this._closeFlow(false);
      this._flash(done ? (flow.rule ? "Rule updated" : "Rule added") : message || step.reason);
      setTimeout(() => this._load(), 1200);
      return;
    }
    this._drawFlow();
  }

  async _submit(payload) {
    const flow = this._flow;
    flow.busy = true;
    this._drawFlow();
    try {
      this._setStep(await this._hass.callApi("POST", `config/config_entries/subentries/flow/${flow.step.flow_id}`, payload));
    } catch (err) {
      flow.busy = false;
      flow.error = err.body?.message || err.message || String(err);
      this._drawFlow();
    }
  }

  async _deleteRule() {
    const rule = this._flow?.rule;
    if (!rule || !confirm(`Delete the rule "${rule.title}"?`)) return;
    try {
      await this._hass.callWS({ type: "config_entries/subentries/delete", entry_id: this._data.entry_id, subentry_id: rule.id });
      this._closeFlow();
      this._flash("Rule deleted");
      setTimeout(() => this._load(), 1200);
    } catch (err) {
      this._flow.error = err.message || String(err);
      this._drawFlow();
    }
  }

  _closeFlow(abort = true) {
    const step = this._flow?.step;
    if (abort && step?.flow_id && step.type !== "create_entry" && step.type !== "abort") {
      this._hass.callApi("DELETE", `config/config_entries/subentries/flow/${step.flow_id}`).catch(() => {});
    }
    this._flow = null;
    this._dialog = null;
    this._render();
  }

  _drawFlow() {
    const flow = this._flow;
    if (!flow || !this._dialog) return;
    const step = flow.step;
    const stepId = step?.step_id;
    const title = (step && this._fill(this._t(`step.${stepId}.title`), step.description_placeholders))
      || (flow.rule ? `Edit ${flow.rule.title}` : "Add rule");
    const desc = step ? this._fill(this._t(`step.${stepId}.description`), step.description_placeholders) : "";

    const body = el("div", { class: "dlg-body" });
    if (flow.error) body.append(el("div", { class: "error" }, icon("mdi:alert-circle"), el("span", { text: flow.error })));
    if (desc) body.append(el("p", { class: "dlg-desc", text: desc }));

    const footer = el("div", { class: "dlg-foot" });
    if (flow.rule) footer.append(el("button", { class: "link danger", onclick: () => this._deleteRule() },
      icon("mdi:delete-outline"), el("span", { text: "Delete rule" })));
    footer.append(el("div", { class: "grow" }));

    if (!step) {
      if (!flow.error) body.append(el("div", { class: "loading", text: "Opening…" }));
    } else if (step.type === "menu") {
      const options = Array.isArray(step.menu_options) ? step.menu_options : Object.keys(step.menu_options);
      const menuIcons = { device: "mdi:devices", entity: "mdi:shape-outline", group: "mdi:home-group",
        scan: "mdi:radar", edit_delivery: "mdi:send-outline", edit_checks: "mdi:format-list-checks", edit_group: "mdi:home-group" };
      const list = el("div", { class: "menu" });
      for (const opt of options) {
        const label = this._t(`step.${stepId}.menu_options.${opt}`)
          || (!Array.isArray(step.menu_options) && step.menu_options[opt]) || opt;
        list.append(el("button", { class: "menu-item", disabled: flow.busy, onclick: () => this._submit({ next_step_id: opt }) },
          el("div", { class: "menu-icon" }, icon(menuIcons[opt] || "mdi:chevron-right")),
          el("span", { text: label }), icon("mdi:chevron-right")));
      }
      body.append(list);
    } else if (step.type === "form") {
      const form = document.createElement("ha-form");
      form.hass = this._hass;
      form.schema = step.data_schema;
      form.data = flow.data;
      form.error = step.errors || {};
      form.computeLabel = (field) => this._t(`step.${stepId}.data.${field.name}`) || field.name;
      form.computeHelper = (field) => this._t(`step.${stepId}.data_description.${field.name}`);
      form.computeError = (error) => this._t(`error.${error}`) || error;
      form.localizeValue = (key) => (this._localize ? this._localize(`component.home_alerts.selector.${key}`) : key);
      form.addEventListener("value-changed", (ev) => {
        flow.data = ev.detail.value;
        form.data = flow.data;
      });
      body.append(form);
      footer.append(el("button", { class: "btn", disabled: flow.busy, onclick: () => this._submit(flow.data) },
        el("span", { text: flow.busy ? "Working…" : step.last_step === false ? "Next" : "Save" })));
    }

    const box = el("div", { class: "dialog", role: "dialog", "aria-modal": "true" },
      el("div", { class: "dlg-head" },
        el("div", { class: "dlg-title", text: title }),
        el("button", { class: "icon-btn", title: "Close", onclick: () => this._closeFlow() }, icon("mdi:close"))),
      body, footer);
    this._dialog.replaceChildren(box);
  }

  // ------------------------------------------------------------- activity

  _activity(data) {
    const wrap = el("div", { class: "stack" });
    wrap.append(this._chart(data.stats));
    if (!data.history.length) {
      wrap.append(el("div", { class: "empty card" }, el("div", { class: "empty-art" }, icon("mdi:history")),
        el("h3", { text: "Nothing yet" }), el("p", { text: "Alerts you receive show up here." })));
      return wrap;
    }
    let currentDay = null;
    let list = null;
    for (const item of data.history) {
      const day = dayLabel(item.time);
      if (day !== currentDay) {
        currentDay = day;
        wrap.append(el("h2", { class: "section", text: day }));
        list = el("div", { class: "card timeline" });
        wrap.append(list);
      }
      const [ic, word] = OUTCOME[item.outcome] || (String(item.outcome).startsWith("repeat")
        ? ["mdi:repeat", `Repeated (${item.outcome.split(" ")[1]})`] : ["mdi:circle-small", item.outcome]);
      const p = PRIORITY[item.priority] || null;
      const targets = el("div", { class: "targets" });
      for (const target of item.targets || []) {
        const kind = target.split(":")[0];
        targets.append(icon(TARGET_ICON[kind] || "mdi:bell", { title: target }));
      }
      list.append(el("div", { class: "event", style: p ? `--c:${p.colour}` : "" },
        el("div", { class: "event-time", text: timeOf(item.time) }),
        el("div", { class: "event-dot" }),
        el("div", { class: "event-body" },
          el("div", { class: "event-title", text: item.message ? `${item.title}: ${item.message}` : item.title }),
          el("div", { class: "event-meta" }, icon(ic), el("span", { text: word }), targets))));
    }
    return wrap;
  }

  _chart(stats) {
    const card = el("div", { class: "card chart" });
    card.append(el("div", { class: "chart-head" },
      el("h3", { text: "Last 14 days" }),
      el("div", { class: "legend" }, ...["critical", "urgent", "normal", "info"].map((k) =>
        el("span", { class: "legend-item" }, el("span", { class: "swatch", style: `background:${PRIORITY[k].colour}` }),
          el("span", { text: PRIORITY[k].word }))))));
    const max = Math.max(1, ...stats.days.map((d) => d.critical + d.urgent + d.normal + d.info));
    const bars = el("div", { class: "bars" });
    for (const day of stats.days) {
      const total = day.critical + day.urgent + day.normal + day.info;
      const col = el("div", { class: "bar-col", title: `${day.date}: ${total}` });
      const stack = el("div", { class: "bar" });
      for (const k of ["info", "normal", "urgent", "critical"]) {
        if (day[k]) stack.append(el("div", { style: `height:${(day[k] / max) * 100}%;background:${PRIORITY[k].colour}` }));
      }
      col.append(el("div", { class: "bar-total", text: total ? String(total) : "" }), stack,
        el("div", { class: "bar-label", text: new Date(`${day.date}T12:00`).toLocaleDateString(undefined, { weekday: "narrow" }) }));
      bars.append(col);
    }
    card.append(bars);
    return card;
  }
}

const STYLE = `
  :host { display:block; height:100%; color:var(--primary-text-color); font-family:var(--ha-font-family-body, Roboto, sans-serif); --radius:16px; --accent:var(--primary-color, #3e63dd); }
  .frame { display:flex; flex-direction:column; height:100vh; background:var(--primary-background-color); }
  .toolbar { display:flex; align-items:center; gap:4px; height:56px; padding:0 12px; background:var(--app-header-background-color, var(--primary-background-color)); color:var(--app-header-text-color, var(--primary-text-color)); border-bottom:1px solid var(--divider-color); flex:none; }
  .toolbar-title { font-size:20px; margin-left:12px; }
  .scroller { flex:1; overflow-y:auto; }
  .page { max-width:1040px; margin:0 auto; padding:20px 16px 96px; }
  ha-icon { --mdc-icon-size:20px; display:inline-flex; }

  .hero { position:relative; overflow:hidden; border-radius:24px; padding:24px; color:#fff; background:linear-gradient(135deg, #2f6f5e 0%, #1f4e79 100%); box-shadow:0 10px 30px rgba(0,0,0,.18); }
  .hero.active { background:linear-gradient(135deg, #3e63dd 0%, #5b3ad1 100%); }
  .hero.critical { background:linear-gradient(135deg, #e5484d 0%, #b3261e 60%, #7a1c1c 100%); }
  .hero::after { content:""; position:absolute; right:-80px; top:-80px; width:260px; height:260px; border-radius:50%; background:rgba(255,255,255,.08); }
  .hero-main { display:flex; align-items:center; gap:20px; flex-wrap:wrap; position:relative; z-index:1; }
  .bell { width:72px; height:72px; border-radius:50%; display:grid; place-items:center; background:rgba(255,255,255,.18); flex:none; }
  .bell ha-icon { --mdc-icon-size:38px; }
  .bell.critical ha-icon { animation:ring 1.6s ease-in-out infinite; transform-origin:50% 10%; }
  .bell.critical { animation:pulse 1.6s ease-out infinite; }
  .bell.active ha-icon { animation:ring 3s ease-in-out infinite; transform-origin:50% 10%; }
  @keyframes ring { 0%,60%,100% { transform:rotate(0) } 10% { transform:rotate(14deg) } 20% { transform:rotate(-12deg) } 30% { transform:rotate(8deg) } 40% { transform:rotate(-6deg) } 50% { transform:rotate(3deg) } }
  @keyframes pulse { 0% { box-shadow:0 0 0 0 rgba(255,255,255,.45) } 100% { box-shadow:0 0 0 22px rgba(255,255,255,0) } }
  .hero-text { flex:1; min-width:220px; }
  .headline { font-size:26px; font-weight:600; letter-spacing:-.01em; }
  .sub { opacity:.85; margin-top:2px; }
  .route { display:inline-flex; align-items:center; gap:8px; margin-top:12px; padding:6px 12px; border-radius:999px; background:rgba(255,255,255,.16); font-size:14px; }
  .route ha-icon { --mdc-icon-size:18px; }
  .hero-actions { display:flex; gap:8px; flex-wrap:wrap; }
  .tiles { display:grid; grid-template-columns:repeat(auto-fit, minmax(96px, 1fr)); gap:10px; margin-top:20px; position:relative; z-index:1; }
  .tile { background:rgba(255,255,255,.14); border-radius:14px; padding:10px 14px; }
  .tile-value { font-size:22px; font-weight:600; }
  .tile-label { font-size:12px; opacity:.8; text-transform:uppercase; letter-spacing:.05em; }

  .tabs { display:flex; gap:6px; margin:20px 0 16px; padding:4px; border-radius:999px; background:var(--secondary-background-color, rgba(127,127,127,.12)); overflow-x:auto; }
  .tab { flex:1; display:inline-flex; align-items:center; justify-content:center; gap:8px; border:none; background:none; color:var(--secondary-text-color); padding:10px 14px; border-radius:999px; font:inherit; font-size:14px; cursor:pointer; white-space:nowrap; transition:background .15s, color .15s; }
  .tab.on { background:var(--card-background-color); color:var(--primary-text-color); box-shadow:0 1px 4px rgba(0,0,0,.12); font-weight:500; }
  .count { background:var(--accent); color:#fff; border-radius:999px; font-size:11px; padding:1px 7px; }

  .card { background:var(--card-background-color); border-radius:var(--radius); box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.12)); border:1px solid var(--divider-color); }
  .stack { display:flex; flex-direction:column; gap:12px; }
  .section { font-size:13px; font-weight:600; text-transform:uppercase; letter-spacing:.06em; color:var(--secondary-text-color); margin:12px 4px 0; }
  .intro { color:var(--secondary-text-color); margin:0 4px; line-height:1.5; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(240px, 1fr)); gap:12px; }
  .row-end { display:flex; justify-content:flex-end; }

  .btn { display:inline-flex; align-items:center; gap:8px; border:none; border-radius:999px; padding:10px 18px; font:inherit; font-size:14px; font-weight:500; cursor:pointer; background:var(--accent); color:var(--text-primary-color, #fff); transition:transform .1s, filter .15s; }
  .btn:hover { filter:brightness(1.08); } .btn:active { transform:scale(.97); }
  .btn.light { background:#fff; color:#1c2024; }
  .btn.ghost { background:rgba(255,255,255,.16); color:#fff; }
  .btn.small { padding:6px 14px; font-size:13px; }
  .btn[disabled] { opacity:.6; cursor:default; }
  .link { background:none; border:none; color:var(--accent); font:inherit; font-size:14px; cursor:pointer; padding:6px 8px; }
  .link.light { color:#fff; opacity:.85; }

  .pill { display:inline-block; font-size:11px; font-weight:600; padding:2px 9px; border-radius:999px; color:var(--c); background:color-mix(in srgb, var(--c) 14%, transparent); }
  .dot { opacity:.5; }

  .alert { display:flex; align-items:center; gap:14px; padding:14px 16px; border-left:5px solid var(--c); }
  .alert-icon { width:42px; height:42px; border-radius:12px; display:grid; place-items:center; color:var(--c); background:color-mix(in srgb, var(--c) 14%, transparent); flex:none; }
  .alert-body { flex:1; min-width:0; }
  .alert-title { font-weight:500; font-size:15px; overflow-wrap:anywhere; }
  .alert-meta { display:flex; align-items:center; gap:8px; flex-wrap:wrap; color:var(--secondary-text-color); font-size:13px; margin-top:4px; }

  .empty { text-align:center; padding:36px 20px; color:var(--secondary-text-color); }
  .empty h3 { color:var(--primary-text-color); margin:12px 0 4px; font-weight:500; }
  .empty p { margin:0 0 16px; }
  .empty-art { width:84px; height:84px; margin:0 auto; border-radius:50%; display:grid; place-items:center; background:color-mix(in srgb, var(--accent) 12%, transparent); color:var(--accent); }
  .empty-art ha-icon { --mdc-icon-size:44px; }
  .loading { padding:40px; text-align:center; color:var(--secondary-text-color); }
  .error { display:flex; gap:8px; align-items:center; background:#e5484d; color:#fff; padding:10px 14px; border-radius:12px; margin-bottom:12px; }

  .pick-card { text-align:left; font:inherit; color:inherit; padding:16px; cursor:pointer; transition:border-color .15s, box-shadow .15s; }
  .pick-card.on { border-color:var(--accent); box-shadow:0 0 0 2px color-mix(in srgb, var(--accent) 35%, transparent); }
  .pick-top { display:flex; justify-content:space-between; align-items:center; }
  .pick-icon { width:40px; height:40px; border-radius:12px; display:grid; place-items:center; background:color-mix(in srgb, var(--accent) 12%, transparent); color:var(--accent); }
  .check { color:var(--accent); } .check ha-icon { --mdc-icon-size:24px; }
  .pick-title { font-weight:600; margin-top:12px; }
  .pick-desc { color:var(--secondary-text-color); font-size:13px; margin:4px 0 10px; line-height:1.4; }
  .pick-meta { display:flex; gap:8px; align-items:center; font-size:13px; color:var(--secondary-text-color); }

  .cat { overflow:hidden; }
  .cat-head { display:flex; align-items:center; gap:10px; padding:12px 14px; }
  .cat-toggle { background:none; border:none; color:var(--secondary-text-color); cursor:pointer; padding:4px; border-radius:8px; }
  .cat-icon { width:36px; height:36px; border-radius:10px; display:grid; place-items:center; background:color-mix(in srgb, var(--accent) 12%, transparent); color:var(--accent); flex:none; }
  .cat-title { flex:1; display:flex; flex-direction:column; font-weight:600; }
  .cat-count { font-weight:400; font-size:12px; color:var(--secondary-text-color); }
  .item { display:flex; align-items:center; gap:12px; padding:10px 16px 10px 20px; border-top:1px solid var(--divider-color); cursor:pointer; transition:background .12s; }
  .item:hover { background:color-mix(in srgb, var(--accent) 5%, transparent); }
  .box { color:var(--secondary-text-color); } .item.on .box { color:var(--accent); }
  .box ha-icon { --mdc-icon-size:22px; }
  .item-text { flex:1; min-width:0; }
  .item-name { overflow-wrap:anywhere; }
  .item-label { font-size:13px; color:var(--secondary-text-color); }
  .spacer { height:40px; }

  .install-bar { position:fixed; left:50%; bottom:20px; transform:translateX(-50%); width:min(760px, calc(100% - 32px)); display:flex; align-items:center; gap:12px; padding:12px 12px 12px 20px; border-radius:999px; background:#1c2024; color:#fff; box-shadow:0 12px 32px rgba(0,0,0,.3); animation:rise .2s ease-out; z-index:5; }
  .install-text { flex:1; display:flex; flex-direction:column; font-size:13px; } .install-text span { opacity:.7; }
  @keyframes rise { from { transform:translate(-50%, 20px); opacity:0 } to { transform:translate(-50%, 0); opacity:1 } }
  .toast { position:fixed; left:50%; top:72px; transform:translateX(-50%); background:#1c2024; color:#fff; padding:10px 18px; border-radius:999px; box-shadow:0 8px 24px rgba(0,0,0,.25); z-index:6; animation:fade .2s ease-out; }
  @keyframes fade { from { opacity:0 } to { opacity:1 } }

  .rule { padding:16px; display:flex; flex-direction:column; gap:10px; border-top:4px solid var(--c); transition:opacity .15s; }
  .rule.off { opacity:.55; }
  .rule-top { display:flex; justify-content:space-between; align-items:center; }
  .rule-icon { width:40px; height:40px; border-radius:12px; display:grid; place-items:center; color:var(--c); background:color-mix(in srgb, var(--c) 14%, transparent); }
  .rule-title { font-weight:600; font-size:15px; overflow-wrap:anywhere; }
  .rule-meta { display:flex; gap:8px; align-items:center; color:var(--secondary-text-color); font-size:13px; }
  .chips { display:flex; gap:6px; flex-wrap:wrap; }
  .chip { display:inline-flex; align-items:center; gap:4px; font-size:12px; padding:3px 9px; border-radius:999px; background:var(--secondary-background-color, rgba(127,127,127,.12)); color:var(--secondary-text-color); }
  .chip ha-icon { --mdc-icon-size:14px; }
  .switch { width:44px; height:26px; border-radius:999px; border:none; background:var(--disabled-color, #bdbdbd); position:relative; cursor:pointer; transition:background .15s; flex:none; }
  .switch.on { background:var(--accent); }
  .knob { position:absolute; top:3px; left:3px; width:20px; height:20px; border-radius:50%; background:#fff; box-shadow:0 1px 3px rgba(0,0,0,.3); transition:left .15s; }
  .switch.on .knob { left:21px; }

  .chart { padding:16px 18px; }
  .chart-head { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; }
  .chart-head h3 { margin:0; font-size:15px; font-weight:600; }
  .legend { display:flex; gap:12px; font-size:12px; color:var(--secondary-text-color); }
  .legend-item { display:inline-flex; gap:6px; align-items:center; }
  .swatch { width:10px; height:10px; border-radius:3px; }
  .bars { display:grid; grid-template-columns:repeat(14, 1fr); gap:6px; height:150px; margin-top:14px; align-items:end; }
  .bar-col { display:flex; flex-direction:column; align-items:center; height:100%; justify-content:flex-end; gap:4px; }
  .bar { width:100%; max-width:28px; height:100px; display:flex; flex-direction:column-reverse; border-radius:6px; overflow:hidden; background:var(--secondary-background-color, rgba(127,127,127,.1)); }
  .bar-total { font-size:11px; color:var(--secondary-text-color); height:14px; }
  .bar-label { font-size:11px; color:var(--secondary-text-color); }

  .timeline { padding:6px 0; }
  .event { display:grid; grid-template-columns:56px 14px 1fr; gap:10px; padding:10px 16px; align-items:start; }
  .event + .event { border-top:1px solid var(--divider-color); }
  .event-time { color:var(--secondary-text-color); font-size:13px; padding-top:1px; }
  .event-dot { width:10px; height:10px; border-radius:50%; margin-top:5px; background:var(--c, var(--disabled-color, #bdbdbd)); }
  .event-title { overflow-wrap:anywhere; }
  .event-meta { display:flex; align-items:center; gap:6px; color:var(--secondary-text-color); font-size:12px; margin-top:3px; }
  .event-meta ha-icon { --mdc-icon-size:15px; }
  .targets { display:inline-flex; gap:4px; margin-left:6px; }


  .rule-actions { display:flex; align-items:center; gap:6px; }
  .icon-btn { background:none; border:none; color:var(--secondary-text-color); cursor:pointer; width:36px; height:36px; border-radius:50%; display:grid; place-items:center; }
  .icon-btn:hover { background:color-mix(in srgb, var(--primary-text-color) 8%, transparent); color:var(--primary-text-color); }
  .overlay { position:fixed; inset:0; background:rgba(0,0,0,.45); display:grid; place-items:center; z-index:10; animation:fade .15s ease-out; padding:16px; }
  .dialog { width:min(560px, 100%); max-height:calc(100vh - 32px); display:flex; flex-direction:column; background:var(--card-background-color, #fff); color:var(--primary-text-color); border-radius:24px; box-shadow:0 24px 64px rgba(0,0,0,.35); overflow:hidden; animation:pop .18s ease-out; }
  @keyframes pop { from { transform:scale(.96); opacity:0 } to { transform:scale(1); opacity:1 } }
  .dlg-head { display:flex; align-items:center; gap:8px; padding:18px 14px 6px 22px; }
  .dlg-title { flex:1; font-size:19px; font-weight:600; }
  .dlg-body { padding:6px 22px 12px; overflow-y:auto; }
  .dlg-desc { color:var(--secondary-text-color); margin:0 0 12px; line-height:1.45; white-space:pre-line; }
  .dlg-foot { display:flex; align-items:center; gap:8px; padding:12px 18px 18px; border-top:1px solid var(--divider-color); }
  .grow { flex:1; }
  .link.danger { color:var(--error-color, #e5484d); display:inline-flex; align-items:center; gap:4px; }
  .menu { display:flex; flex-direction:column; gap:8px; }
  .menu-item { display:flex; align-items:center; gap:12px; text-align:left; font:inherit; color:inherit; padding:12px 14px; border-radius:14px; border:1px solid var(--divider-color); background:none; cursor:pointer; transition:border-color .15s, background .15s; }
  .menu-item:hover { border-color:var(--accent); background:color-mix(in srgb, var(--accent) 6%, transparent); }
  .menu-item span { flex:1; }
  .menu-icon { width:36px; height:36px; border-radius:10px; display:grid; place-items:center; background:color-mix(in srgb, var(--accent) 12%, transparent); color:var(--accent); flex:none; }


  .muted { opacity:.7; } .mono { font-family:var(--code-font-family, monospace); font-size:12px; }
  .item-wrap { border-top:1px solid var(--divider-color); }
  .item-wrap > .item { border-top:none; }
  .item-more { padding:4px 18px 14px 56px; }
  .details { display:grid; grid-template-columns:repeat(auto-fill, minmax(200px, 1fr)); gap:8px 16px; padding:12px 14px; border-radius:12px; background:var(--secondary-background-color, rgba(127,127,127,.08)); }
  .detail { display:flex; flex-direction:column; min-width:0; }
  .detail-k { font-size:11px; text-transform:uppercase; letter-spacing:.05em; color:var(--secondary-text-color); }
  .detail-v { overflow-wrap:anywhere; }
  .group-card { padding:0; overflow:hidden; transition:border-color .15s, box-shadow .15s; }
  .group-card.on { border-color:var(--accent); box-shadow:0 0 0 2px color-mix(in srgb, var(--accent) 35%, transparent); }
  .group-top { display:flex; gap:14px; align-items:flex-start; padding:16px; cursor:pointer; }
  .group-top .pick-title { margin-top:0; }
  .group-bar { display:flex; align-items:center; gap:4px; padding:4px 10px; border-top:1px solid var(--divider-color); }
  .group-bar .link, .item-more .link { display:inline-flex; align-items:center; gap:6px; }
  .covers { max-height:340px; overflow-y:auto; border-top:1px solid var(--divider-color); }
  .cover-row { display:flex; align-items:center; gap:12px; padding:8px 16px; }
  .cover-row + .cover-row { border-top:1px solid var(--divider-color); }
  .cover-side { display:flex; flex-direction:column; align-items:flex-end; font-size:12px; color:var(--secondary-text-color); }
  .cover-state { font-weight:500; color:var(--primary-text-color); }
  .cat-icon.muted { color:var(--secondary-text-color); background:var(--secondary-background-color, rgba(127,127,127,.12)); }
  .auto { padding:16px; display:flex; flex-direction:column; gap:12px; }
  .auto.done { opacity:.8; }
  .auto-head { display:flex; align-items:center; gap:12px; }
  .auto-lines { display:flex; flex-direction:column; gap:6px; font-size:14px; }
  .auto-line { display:flex; align-items:center; gap:8px; } .auto-line ha-icon { --mdc-icon-size:18px; }
  .auto-line.warn { color:var(--warning-color, #f76b15); }
  .auto-actions { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .auto-actions .link { display:inline-flex; align-items:center; gap:6px; }
  .status { font-size:11px; font-weight:600; padding:2px 8px; border-radius:999px; }
  .status.ready { color:var(--accent); background:color-mix(in srgb, var(--accent) 14%, transparent); }
  .status.ok { color:#2f9e44; background:color-mix(in srgb, #2f9e44 14%, transparent); }
  .status.warn { color:#f76b15; background:color-mix(in srgb, #f76b15 14%, transparent); }
  .select { font:inherit; font-size:13px; padding:7px 10px; border-radius:999px; border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color); }
  .btn.ghost-dark { background:var(--secondary-background-color, rgba(127,127,127,.15)); color:var(--primary-text-color); }

  .auto-chip { color:var(--accent); background:color-mix(in srgb, var(--accent) 12%, transparent); }
  .cat-section { display:flex; align-items:center; gap:10px; margin:14px 4px 0; }
  .section.flat { margin:0; flex:1; }
  .as-link { background:none; border:none; padding:0; text-align:left; font:inherit; color:inherit; cursor:pointer; }
  .as-link:hover { text-decoration:underline; }
  .dialog.wide { width:min(720px, 100%); }
  .send-edit { display:flex; flex-direction:column; gap:10px; padding:14px; margin-bottom:10px; }
  .field { display:flex; flex-direction:column; gap:4px; font-size:13px; color:var(--secondary-text-color); }
  .text-input { font:inherit; font-size:14px; padding:8px 10px; border-radius:10px; border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color); resize:vertical; }
  .chip.pick { cursor:pointer; border:1px solid var(--divider-color); background:none; font:inherit; font-size:12px; }
  .chip.pick.on { border-color:var(--accent); color:var(--accent); background:color-mix(in srgb, var(--accent) 12%, transparent); }
  .info-meta { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-bottom:4px; }
  .logic { margin:6px 0 4px; padding-left:20px; line-height:1.55; }
  .logic li + li { margin-top:4px; }
  .watch { overflow:hidden; box-shadow:none; }
  .watch-row { display:flex; align-items:flex-start; gap:12px; padding:10px 14px; }
  .watch-row + .watch-row { border-top:1px solid var(--divider-color); }
  .dot-status { width:10px; height:10px; border-radius:50%; margin-top:6px; flex:none; background:#2f9e44; }
  .dot-status.warn { background:#f76b15; } .dot-status.bad { background:#e5484d; }
  .pad { padding:8px 14px; }
  .small-link { font-size:12px; padding:2px 0; display:inline-flex; align-items:center; gap:3px; }
  .small-link ha-icon { --mdc-icon-size:15px; }
  @media (max-width:600px) {
    .page { padding:12px 10px 96px; }
    .hero { padding:18px; border-radius:20px; }
    .headline { font-size:21px; }
    .bell { width:56px; height:56px; } .bell ha-icon { --mdc-icon-size:30px; }
    .tab span:not(.count) { display:none; }
    .bars { gap:3px; }
  }
`;

customElements.define("home-alerts-panel", HomeAlertsPanel);
