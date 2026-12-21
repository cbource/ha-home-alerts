"""The Home Alerts sidebar page and the data it reads."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from .const import CONF_SIDEBAR, DOMAIN, PRIORITIES, SUBENTRY_RULE
from .convert import async_prepare, async_scan
from .explain import explain_rule
from .group import change_members
from .linked import apply_sends, async_linked, set_category
from .naming import category_info, infer_category
from .recommend import async_dismiss, async_install, async_recommendations
from .torule import PREF as RULE_PREF
from .torule import async_to_rule, async_undo_rule

URL_PATH = "home-alerts"
STATIC_URL = f"/{DOMAIN}_static/panel.js"
_FILE = Path(__file__).parent / "frontend" / "panel.js"
_STATIC_DONE = f"{DOMAIN}_static_registered"
_PANEL_DONE = f"{DOMAIN}_panel_registered"
_WS_DONE = f"{DOMAIN}_ws_registered"


async def async_update_panel(hass: HomeAssistant, entry_settings: dict[str, Any] | None) -> None:
    """Show the page (admin only) when enabled, remove it otherwise."""
    if "frontend" not in hass.config.components or hass.http is None:
        return
    if not hass.data.get(_WS_DONE):
        websocket_api.async_register_command(hass, ws_overview)
        websocket_api.async_register_command(hass, ws_recommendations)
        websocket_api.async_register_command(hass, ws_install)
        for command in (
            ws_dismiss,
            ws_automations,
            ws_convert,
            ws_undo,
            ws_rule,
            ws_automation_category,
            ws_group_member,
            ws_edit_sends,
        ):
            websocket_api.async_register_command(hass, command)
        hass.data[_WS_DONE] = True
    wanted = entry_settings is not None and entry_settings.get(CONF_SIDEBAR, True)
    if not wanted:
        remove_panel(hass)
        return
    if hass.data.get(_PANEL_DONE):
        return
    if not hass.data.get(_STATIC_DONE):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(_FILE), cache_headers=False)]
        )
        hass.data[_STATIC_DONE] = True
    integration = await async_get_integration(hass, DOMAIN)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=URL_PATH,
        webcomponent_name="home-alerts-panel",
        sidebar_title="Alerts",
        sidebar_icon="mdi:bell-badge",
        module_url=f"{STATIC_URL}?v={integration.version}",
        require_admin=True,
        config={},
    )
    hass.data[_PANEL_DONE] = True


@callback
def remove_panel(hass: HomeAssistant) -> None:
    """Remove the page if it is there."""
    if hass.data.pop(_PANEL_DONE, None):
        frontend.async_remove_panel(hass, URL_PATH)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "home_alerts/overview"})
@websocket_api.async_response
async def ws_overview(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Everything the sidebar page shows."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        connection.send_result(msg["id"], {"loaded": False})
        return
    entry = entries[0]
    engine = entry.runtime_data
    registry = er.async_get(hass)
    rules = []
    for sid, sub in entry.subentries.items():
        if sub.subentry_type != SUBENTRY_RULE:
            continue
        switch = registry.async_get_entity_id("switch", DOMAIN, f"{sid}_enabled")
        rules.append(
            {
                "id": sid,
                "title": sub.title,
                "enabled": engine.enabled.get(sid, True),
                "switch": switch,
                "watched": engine.sizes.get(sid, 0),
                "group": bool(sub.data.get("group")),
                "priority": sub.data.get("priority", "normal"),
                "destinations": sub.data.get("destinations", []),
                "category": infer_category(hass, dict(sub.data)),
                "from_automation": (sub.unique_id or "").removeprefix("from_")
                if (sub.unique_id or "").startswith("from_")
                else None,
            }
        )
    connection.send_result(
        msg["id"],
        {
            "loaded": True,
            "entry_id": entry.entry_id,
            "pc_in_use": engine.router.pc_in_use(),
            "has_pc": engine.router.pc is not None,
            "rules": sorted(rules, key=lambda r: r["title"].lower()),
            "categories": category_info(),
            "automations": async_linked(hass, engine),
            "active": engine.active_alerts(),
            "history": engine.history[:100],
            "stats": engine.stats(),
            "held": len(engine.held),
            "digest": len(engine.digest),
            "digest_time": engine.digest_time.strftime("%H:%M") if engine.digest_time else None,
            "quiet": engine._quiet_now(),
        },
    )


def _loaded_entry(hass: HomeAssistant):
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0] if entries else None


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "home_alerts/recommendations"})
@callback
def ws_recommendations(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Recommended alerts not set up yet, by category."""
    entry = _loaded_entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Home Alerts is not set up")
        return
    connection.send_result(msg["id"], async_recommendations(hass, entry))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "home_alerts/install", vol.Required("keys"): [str]}
)
@callback
def ws_install(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add the chosen recommendations as rules."""
    entry = _loaded_entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Home Alerts is not set up")
        return
    connection.send_result(msg["id"], async_install(hass, entry, msg["keys"]))


def _guard(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]):
    entry = _loaded_entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Home Alerts is not set up")
    return entry


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "home_alerts/dismiss",
        vol.Required("key"): str,
        vol.Optional("dismissed", default=True): bool,
    }
)
@callback
def ws_dismiss(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Hide a recommendation, or bring it back."""
    if (entry := _guard(hass, connection, msg)) is None:
        return
    async_dismiss(entry, msg["key"], msg["dismissed"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "home_alerts/automations"})
@callback
def ws_automations(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Automations that send notifications Home Alerts could take over."""
    if (entry := _guard(hass, connection, msg)) is None:
        return
    connection.send_result(msg["id"], {"automations": async_scan(hass, entry.runtime_data)})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "home_alerts/convert",
        vol.Required("entity_id"): str,
        vol.Optional("priority"): vol.In(PRIORITIES),
        vol.Optional("mode", default="link"): vol.In(["link", "rule"]),
    }
)
@callback
def ws_convert(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The rewritten automation; the page saves it through the automation editor API."""
    if (entry := _guard(hass, connection, msg)) is None:
        return
    if msg["mode"] == "rule":
        result = async_to_rule(hass, entry, msg["entity_id"], msg.get("priority"))
        if result is not None and "error" in result:
            connection.send_error(
                msg["id"], "not_convertible", f"Can't become a rule: {result['error']}"
            )
            return
    else:
        result = async_prepare(hass, entry.runtime_data, msg["entity_id"], msg.get("priority"))
    if result is None:
        connection.send_error(msg["id"], "not_convertible", "Nothing to convert here")
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "home_alerts/undo", vol.Required("entity_id"): str}
)
@callback
def ws_undo(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The automation as it was before conversion."""
    if (entry := _guard(hass, connection, msg)) is None:
        return
    if msg["entity_id"] in entry.runtime_data.prefs.get(RULE_PREF, {}):
        connection.send_result(msg["id"], async_undo_rule(hass, entry, msg["entity_id"]))
        return
    original = entry.runtime_data.prefs.get("converted", {}).get(msg["entity_id"])
    if not original or not original.get("id"):
        connection.send_error(msg["id"], "not_found", "No saved copy of this automation")
        return
    connection.send_result(msg["id"], {"id": original["id"], "config": original})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "home_alerts/rule", vol.Required("rule_id"): str}
)
@callback
def ws_rule(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One rule's logic in plain words, for the read-only info view."""
    if (entry := _guard(hass, connection, msg)) is None:
        return
    sub = entry.subentries.get(msg["rule_id"])
    if sub is None or sub.subentry_type != SUBENTRY_RULE:
        connection.send_error(msg["id"], "not_found", "No such rule")
        return
    connection.send_result(msg["id"], explain_rule(hass, entry.runtime_data, sub))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "home_alerts/automation_category",
        vol.Required("entity_id"): str,
        vol.Optional("category"): vol.Any(str, None),
    }
)
@callback
def ws_automation_category(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put an automation that sends through Home Alerts in a category."""
    if (entry := _guard(hass, connection, msg)) is None:
        return
    set_category(entry.runtime_data, msg["entity_id"], msg.get("category"))
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "home_alerts/group_member",
        vol.Required("rule_id"): str,
        vol.Required("entity_id"): str,
        vol.Required("include"): bool,
    }
)
@callback
def ws_group_member(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add an entity to a whole-home rule, or remove it for good."""
    if (entry := _guard(hass, connection, msg)) is None:
        return
    sub = entry.subentries.get(msg["rule_id"])
    if sub is None or not sub.data.get("group"):
        connection.send_error(msg["id"], "not_found", "No such whole-home rule")
        return
    group = change_members(sub.data["group"], msg["entity_id"], msg["include"])
    hass.config_entries.async_update_subentry(entry, sub, data={**sub.data, "group": group})
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "home_alerts/edit_sends",
        vol.Required("entity_id"): str,
        vol.Required("sends"): [dict],
    }
)
@callback
def ws_edit_sends(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """An automation with its Home Alerts notifications edited; the page saves it."""
    if _guard(hass, connection, msg) is None:
        return
    from .convert import automation_entities

    for entity in automation_entities(hass):
        raw = getattr(entity, "raw_config", None)
        if entity.entity_id == msg["entity_id"] and isinstance(raw, dict) and raw.get("id"):
            sends = [
                {
                    k: v
                    for k, v in s.items()
                    if (k in ("title", "message") and isinstance(v, str))
                    or (k == "priority" and v in PRIORITIES)
                    or (k == "destinations" and isinstance(v, list))
                }
                for s in msg["sends"]
            ]
            connection.send_result(msg["id"], {"id": raw["id"], "config": apply_sends(raw, sends)})
            return
    connection.send_error(msg["id"], "not_found", "No editable automation with that id")
