"""Automations that send through Home Alerts, shown next to the rules."""

from __future__ import annotations

import copy
from collections import Counter
from typing import Any

from homeassistant.core import HomeAssistant

from .const import CONF_ENTITY_ID, PRIORITY_RANK
from .convert import SEND_ACTION, _action, analyse, automation_entities
from .naming import CATEGORIES, KIND_CATEGORY, template_for
from .suggest import entity_name

CATEGORY_PREF = "automation_categories"


def find_sends(node: Any) -> list[dict[str, Any]]:
    """Every enabled home_alerts.send step in an automation's actions."""
    found: list[dict[str, Any]] = []
    if isinstance(node, list):
        for item in node:
            found += find_sends(item)
    elif isinstance(node, dict):
        if node.get("enabled") is False:
            return found
        if _action(node) == SEND_ACTION:
            data = node.get("data") if isinstance(node.get("data"), dict) else {}
            found.append(
                {
                    "title": str(data.get("title") or ""),
                    "message": str(data.get("message") or ""),
                    "priority": str(data.get("priority") or "normal"),
                    "destinations": list(data.get("destinations") or ["smart"]),
                }
            )
            return found
        for value in node.values():
            found += find_sends(value)
    return found


def _entities(trigger: dict[str, Any]) -> list[str]:
    value = trigger.get("entity_id")
    if isinstance(value, str):
        return [value]
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _for_text(trigger: dict[str, Any]) -> str:
    duration = trigger.get("for")
    if isinstance(duration, dict):
        parts = [f"{v} {k}" for k, v in duration.items() if v]
        return f" for {' '.join(parts)}" if parts else ""
    return f" for {duration}" if duration else ""


def describe_trigger(hass: HomeAssistant, trigger: Any) -> str:
    """'Nursery camera crying sound changes to on for 2 seconds'."""
    if not isinstance(trigger, dict):
        return "A trigger"
    kind = trigger.get("trigger", trigger.get("platform", ""))
    names = ", ".join(entity_name(hass, e) for e in _entities(trigger)) or "an entity"
    if kind == "state":
        to = trigger.get("to")
        text = f"{names} changes to {to}" if to not in (None, "") else f"{names} changes"
        return text + _for_text(trigger)
    if kind == "numeric_state":
        limits = []
        if trigger.get("above") is not None:
            limits.append(f"above {trigger['above']}")
        if trigger.get("below") is not None:
            limits.append(f"below {trigger['below']}")
        return f"{names} goes {' and '.join(limits)}" + _for_text(trigger)
    if kind == "time":
        return f"At {trigger.get('at')}"
    if kind == "event":
        return f"Event {trigger.get('event_type')}"
    if kind == "time_pattern":
        return "On a time pattern"
    return f"A {kind or 'custom'} trigger"


def _category(hass: HomeAssistant, triggers: list[Any]) -> str:
    counts: Counter[str] = Counter()
    for trigger in triggers:
        if not isinstance(trigger, dict):
            continue
        to = trigger.get("to")
        for entity_id in _entities(trigger):
            template = template_for(
                hass, {CONF_ENTITY_ID: entity_id, "condition": "state", "value": to}
            )
            if template is not None:
                counts[KIND_CATEGORY.get(template.kind, "other")] += 1
    return counts.most_common(1)[0][0] if counts else "other"


def async_linked(hass: HomeAssistant, engine: Any) -> list[dict[str, Any]]:
    """Automations whose notifications go through Home Alerts."""
    chosen: dict[str, str] = engine.prefs.get(CATEGORY_PREF, {})
    converted = engine.prefs.get("converted", {})
    result = []
    for entity in automation_entities(hass):
        raw = getattr(entity, "raw_config", None)
        if not isinstance(raw, dict):
            continue
        sends = find_sends(raw.get("actions", raw.get("action")))
        if not sends:
            continue
        triggers = raw.get("triggers", raw.get("trigger")) or []
        if isinstance(triggers, dict):
            triggers = [triggers]
        state = hass.states.get(entity.entity_id)
        category = chosen.get(entity.entity_id)
        plan = analyse(raw, engine.router.phones, engine.router.pc)
        result.append(
            {
                "entity_id": entity.entity_id,
                "id": raw.get("id"),
                "title": str(raw.get("alias") or entity.entity_id),
                "description": str(raw.get("description") or ""),
                "enabled": state is not None and state.state == "on",
                "last_triggered": state.attributes.get("last_triggered") if state else None,
                "converted": entity.entity_id in converted,
                "category": category if category in CATEGORIES else _category(hass, triggers),
                "category_chosen": category in CATEGORIES,
                "priority": max(
                    (s["priority"] for s in sends), key=lambda p: PRIORITY_RANK.get(p, 1)
                ),
                "destinations": sorted({d for s in sends for d in s["destinations"]}),
                "sends": sends,
                "triggers": [describe_trigger(hass, t) for t in triggers],
                "rule_ready": plan["ready"] and bool(raw.get("id")),
                "rule_reason": plan["reason"],
                "rule_notes": plan["notes"],
                "rule_keeps": plan.get("keeps_running", True),
            }
        )
    return sorted(result, key=lambda a: a["title"].lower())


def set_category(engine: Any, entity_id: str, category: str | None) -> None:
    """Choose an automation's category on the Alerts page (None = automatic)."""
    chosen: dict[str, str] = engine.prefs.setdefault(CATEGORY_PREF, {})
    if category in CATEGORIES:
        chosen[entity_id] = category
    else:
        chosen.pop(entity_id, None)
    engine.async_save_prefs()


def apply_sends(raw: dict[str, Any], sends: list[dict[str, Any]]) -> dict[str, Any]:
    """The automation with its home_alerts.send steps changed, in order."""
    new = copy.deepcopy(raw)
    queue = list(sends)

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            if node.get("enabled") is False:
                return
            if _action(node) == SEND_ACTION and queue:
                change = queue.pop(0)
                data = dict(node.get("data") or {})
                for key in ("title", "message", "priority", "destinations"):
                    if key in change:
                        data[key] = change[key]
                node["data"] = data
                return
            for value in node.values():
                walk(value)

    walk(new.get("actions", new.get("action")))
    return new
