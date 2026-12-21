"""A rule's logic in plain words, for the read-only info view."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import label_registry as lr

from .conditions import describe
from .const import (
    CONF_CHECKS,
    CONF_CLEAR,
    CONF_COOLDOWN,
    CONF_DESTINATIONS,
    CONF_ENTITY_ID,
    CONF_FOR_MINUTES,
    CONF_GROUP,
    CONF_MESSAGE,
    CONF_PRIORITY,
    DEST_IN_APP,
    DEST_PC,
    DEST_PHONE,
    DEST_SMART,
    PRIORITY_RANK,
)
from .group import (
    CONF_AREAS,
    CONF_EXCLUDE_ENTITIES,
    CONF_EXCLUDE_LABELS,
    CONF_INCLUDE_ENTITIES,
    CONF_KIND,
    CONF_LABELS,
    CONF_THRESHOLD,
    GROUP_BATTERY,
    resolve_group,
)
from .naming import CATEGORIES, check_label, details, infer_category, where

DETAIL_LIMIT = 300
PRIORITY_TEXT = {
    "info": "Info: silent on phones",
    "normal": "Normal: a usual notification",
    "urgent": "Urgent: breaks through Focus / Do Not Disturb (time-sensitive)",
    "critical": "Critical: sounds even when the phone is on silent",
}
DEST_TEXT = {
    DEST_SMART: "Smart (your PC while you use it, otherwise your phones)",
    DEST_PHONE: "your phones",
    DEST_PC: "your PC",
    DEST_IN_APP: "Home Assistant's notification list",
}


def _names(registry_get, ids: list[str]) -> str:
    names = []
    for item_id in ids:
        item = registry_get(item_id)
        names.append(item.name if item else item_id)
    return ", ".join(names)


def _scope(hass: HomeAssistant, group: dict[str, Any]) -> str:
    parts = []
    if group.get(CONF_AREAS):
        parts.append(f"in {_names(ar.async_get(hass).async_get_area, group[CONF_AREAS])}")
    if group.get(CONF_LABELS):
        parts.append(f"labelled {_names(lr.async_get(hass).async_get_label, group[CONF_LABELS])}")
    if group.get(CONF_EXCLUDE_LABELS):
        labels = _names(lr.async_get(hass).async_get_label, group[CONF_EXCLUDE_LABELS])
        parts.append(f"except those labelled {labels}")
    return (" " + " ".join(parts)) if parts else ""


def _target_text(target: str) -> str:
    if target == "in_app":
        return "notification list"
    kind, service = target.split(":", 1)
    return f"{'PC' if kind == 'pc' else 'phone'} ({service})"


def explain_rule(hass: HomeAssistant, engine: Any, sub: ConfigSubentry) -> dict[str, Any]:
    """Everything a rule does, without opening the editor."""
    data = dict(sub.data)
    rule_id = sub.subentry_id
    priority = data.get(CONF_PRIORITY, "normal")
    group = data.get(CONF_GROUP)
    checks = resolve_group(hass, group) if group else list(data.get(CONF_CHECKS, []))
    destinations = data.get(CONF_DESTINATIONS) or [DEST_SMART]

    summary: list[str] = []
    if group:
        scope = _scope(hass, group)
        if group[CONF_KIND] == GROUP_BATTERY:
            summary.append(
                f"Watches every battery in the home{scope} ({len(checks)} now, new devices are "
                f"added automatically) and alerts when one drops below "
                f"{group.get(CONF_THRESHOLD, 20)} %."
            )
        else:
            summary.append(
                f"Watches one entity per device{scope} ({len(checks)} devices now, new devices "
                f"are added automatically) and alerts when a device has been unavailable for "
                f"{group.get(CONF_FOR_MINUTES, 0)} minutes."
            )
    else:
        summary.append(
            f"Watches {len(checks)} sensor{'s' if len(checks) != 1 else ''} and alerts when any "
            "of the conditions below becomes true."
        )
    own = {c.get(CONF_PRIORITY) for c in checks if c.get(CONF_PRIORITY)}
    if own and own != {priority}:
        summary.append(
            "Priority: each alert below has its own; "
            f"{PRIORITY_TEXT[priority].split(':')[0]} for the rest."
        )
    else:
        summary.append(f"Priority {PRIORITY_TEXT[priority]}.")
    targets = engine.router.targets(destinations, priority)
    summary.append(
        "Sends to "
        + " and ".join(DEST_TEXT.get(d, d) for d in destinations)
        + (
            f". Right now that means: {', '.join(_target_text(t) for t in targets)}."
            if targets
            else ". Right now nothing is reachable."
        )
    )
    if engine.quiet_start and engine.quiet_end:
        quiet = f"{engine.quiet_start:%H:%M} to {engine.quiet_end:%H:%M}"
        if PRIORITY_RANK[priority] < PRIORITY_RANK.get(engine.quiet_min, 2):
            summary.append(f"During quiet hours ({quiet}) it waits and is sent when they end.")
        else:
            summary.append(f"Gets through during quiet hours ({quiet}).")
    if priority == "info" and engine.digest_time:
        summary.append(f"Goes into the daily summary at {engine.digest_time:%H:%M}.")
    if any((c.get(CONF_PRIORITY) or priority) == "critical" for c in checks) and (
        engine.repeat_minutes
    ):
        summary.append(
            f"Critical alerts repeat every {engine.repeat_minutes} min until you press 'Got it'."
        )
    cooldown = int(data.get(CONF_COOLDOWN) or 0)
    summary.append(
        f"Won't send the same alert again within {cooldown} min."
        if cooldown
        else "No cooldown: it can alert again straight away."
    )
    summary.append(
        "Removes the notification when the problem goes away."
        if data.get(CONF_CLEAR, True)
        else "Leaves the notification in place when the problem goes away."
    )
    if not engine.enabled.get(rule_id, True):
        summary.insert(0, "This rule is turned off: it watches nothing until you turn it on.")

    items = []
    for index, check in enumerate(checks[:DETAIL_LIMIT]):
        key = str(check.get("key") or index)
        state = engine.checks.get(f"{rule_id}_{key}")
        status = "ok"
        if state is not None and state.active:
            status = "acknowledged" if state.acked else "alerting"
        elif state is not None and state.pending:
            status = "waiting"
        info = details(hass, check[CONF_ENTITY_ID])
        items.append(
            {
                **info,
                "where": where(info),
                "label": check_label(hass, check),
                "when": describe(check),
                "for_minutes": check.get(CONF_FOR_MINUTES) or 0,
                "message": check.get(CONF_MESSAGE),
                "priority": check.get(CONF_PRIORITY) or priority,
                "status": status,
                "added": bool(group)
                and check[CONF_ENTITY_ID] in (group.get(CONF_INCLUDE_ENTITIES) or []),
            }
        )
    category = infer_category(hass, data)
    return {
        "id": rule_id,
        "title": sub.title,
        "category": category,
        "category_title": CATEGORIES[category][0],
        "priority": priority,
        "destinations": destinations,
        "enabled": engine.enabled.get(rule_id, True),
        "group": bool(group),
        "summary": summary,
        "count": len(checks),
        "checks": items,
        "excluded": [
            {**details(hass, e), "where": where(details(hass, e))}
            for e in ((group.get(CONF_EXCLUDE_ENTITIES) or []) if group else [])
        ],
    }
