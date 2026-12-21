"""Find automations that send notifications and rewrite them to use Home Alerts.

Only the notification steps that go to Home Alerts' own phones, PC or the in-app
notification list are replaced. Everything else (triggers, conditions, speakers,
TV overlays, notifications to other people) is left exactly as it was.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DEST_IN_APP, DEST_SMART, DOMAIN, PRIORITY_RANK, SERVICE_SEND

SEND_ACTION = f"{DOMAIN}.{SERVICE_SEND}"
IN_APP_SERVICES = {"persistent_notification.create", "notify.persistent_notification"}
# Companion app push level -> Home Alerts priority.
LEVEL_PRIORITY = {
    "critical": "critical",
    "time-sensitive": "urgent",
    "active": "normal",
    "passive": "info",
}


@dataclass
class Conversion:
    """Result of rewriting one automation."""

    config: dict[str, Any]
    replaced: int = 0
    sends: int = 0
    priority: str = "normal"
    kept: list[str] = field(default_factory=list)
    uses_home_alerts: bool = False
    notes: list[str] = field(default_factory=list)


def _action(step: dict[str, Any]) -> str | None:
    value = step.get("action", step.get("service"))
    return value if isinstance(value, str) else None


def _priority_of(data: dict[str, Any]) -> str:
    extra = data.get("data")
    if not isinstance(extra, dict):
        return "normal"
    push = extra.get("push") if isinstance(extra.get("push"), dict) else {}
    sound = push.get("sound")
    if isinstance(sound, dict) and str(sound.get("critical")) in ("1", "true", "True"):
        return "critical"
    return LEVEL_PRIORITY.get(str(push.get("interruption-level", "")), "normal")


class _Rewriter:
    def __init__(self, phones: set[str], pc: str | None, alias: str, priority: str | None):
        self.ours = {f"notify.{p}" for p in phones}
        if pc:
            self.ours.add(f"notify.{pc}")
        self.alias = alias
        self.forced = priority
        self.result = Conversion(config={})
        self._found: list[str] = []

    def _kind(self, step: dict[str, Any]) -> str | None:
        action = _action(step)
        if action is None or step.get("enabled") is False:
            return None
        if action == SEND_ACTION:
            self.result.uses_home_alerts = True
            return None
        if action in IN_APP_SERVICES:
            return "in_app"
        if action in self.ours:
            return "device"
        if action.startswith("notify."):
            if action not in self.result.kept:
                self.result.kept.append(action)
            return None
        return None

    def steps(self, steps: Any) -> Any:
        if isinstance(steps, dict):
            return self.steps([steps])
        if not isinstance(steps, list):
            return steps
        out: list[Any] = []
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for step in steps:
            if not isinstance(step, dict):
                out.append(step)
                continue
            kind = self._kind(step)
            data = step.get("data")
            if kind is None or not isinstance(data, dict) or "message" not in data:
                out.append(self.step(step))
                continue
            title = str(data.get("title") or "")
            message = str(data["message"])
            priority = _priority_of(data)
            if (title, message) in merged:
                send = merged[(title, message)]
                self._add(send, kind, priority, data)
                self.result.replaced += 1
                continue
            send_data: dict[str, Any] = {
                "title": title or self.alias,
                "message": message,
                "priority": priority,
                "destinations": [],
            }
            send = {"action": SEND_ACTION, "data": send_data}
            if step.get("continue_on_error"):
                send["continue_on_error"] = True
            self._add(send, kind, priority, data)
            merged[(title, message)] = send
            out.append(send)
            self.result.replaced += 1
            self.result.sends += 1
        return out

    def _add(self, send: dict[str, Any], kind: str, priority: str, data: dict[str, Any]) -> None:
        sd = send["data"]
        dest = DEST_IN_APP if kind == "in_app" else DEST_SMART
        if dest not in sd["destinations"]:
            sd["destinations"].append(dest)
        if PRIORITY_RANK[priority] > PRIORITY_RANK[sd["priority"]]:
            sd["priority"] = priority
        self._found.append(sd["priority"])
        extra = data.get("data")
        if kind == "device" and isinstance(extra, dict):
            if extra.get("tag") and "tag" not in sd:
                sd["tag"] = str(extra["tag"])
            keep = {k: v for k, v in extra.items() if k not in ("push", "tag", "group")}
            if keep and "data" not in sd:
                sd["data"] = keep
        elif kind == "device" and extra is not None:
            self.result.notes.append("Phone extras written as a template were dropped.")

    def step(self, step: dict[str, Any]) -> dict[str, Any]:
        new = dict(step)
        for key in ("sequence", "parallel", "then", "else", "default"):
            if key in new:
                new[key] = self.steps(new[key])
        if isinstance(new.get("choose"), list):
            new["choose"] = [
                {**opt, "sequence": self.steps(opt.get("sequence", []))}
                if isinstance(opt, dict)
                else opt
                for opt in new["choose"]
            ]
        if isinstance(new.get("repeat"), dict):
            new["repeat"] = {
                **new["repeat"],
                "sequence": self.steps(new["repeat"].get("sequence", [])),
            }
        return new


def convert(
    config: dict[str, Any],
    phones: list[str],
    pc: str | None,
    priority: str | None = None,
) -> Conversion:
    """Return the rewritten automation and what changed."""
    alias = str(config.get("alias") or "Home Alerts")
    rewriter = _Rewriter(set(phones), pc, alias, priority)
    new = copy.deepcopy(config)
    key = "actions" if "actions" in new else "action"
    if key in new:
        new[key] = rewriter.steps(new[key])
    result = rewriter.result
    result.config = new
    if rewriter._found:
        result.priority = max(rewriter._found, key=PRIORITY_RANK.__getitem__)
    if priority and result.sends:
        result.priority = priority
        _force_priority(new.get(key), priority)
    return result


def _force_priority(node: Any, priority: str) -> None:
    if isinstance(node, list):
        for item in node:
            _force_priority(item, priority)
    elif isinstance(node, dict):
        if _action(node) == SEND_ACTION and isinstance(node.get("data"), dict):
            node["data"]["priority"] = priority
            return
        for value in node.values():
            _force_priority(value, priority)


def automation_entities(hass: HomeAssistant) -> list[Any]:
    """Loaded automation entities (with their stored config)."""
    from homeassistant.components.automation import DATA_COMPONENT

    component = hass.data.get(DATA_COMPONENT)
    return list(component.entities) if component else []


def async_scan(hass: HomeAssistant, engine: Any) -> list[dict[str, Any]]:
    """Automations that notify Home Alerts' devices, and the ones already converted."""
    router = engine.router
    converted: dict[str, Any] = engine.prefs.setdefault("converted", {})
    stale = []
    found: list[dict[str, Any]] = []
    to_rule: dict[str, Any] = engine.prefs.get(PREF, {})
    for entity in automation_entities(hass):
        raw = getattr(entity, "raw_config", None)
        if not isinstance(raw, dict):
            continue
        state = hass.states.get(entity.entity_id)
        if entity.entity_id in to_rule:
            found.append(
                {
                    "entity_id": entity.entity_id,
                    "name": raw.get("alias") or entity.entity_id,
                    "id": raw.get("id"),
                    "editable": True,
                    "converted": True,
                    "to_rule": True,
                    "rule_id": to_rule[entity.entity_id]["rule_id"],
                    "enabled": state is not None and state.state == "on",
                    "replaced": 0,
                    "sends": 0,
                    "priority": "normal",
                    "kept": [],
                    "notes": [],
                    "rule_ready": False,
                    "rule_reason": None,
                    "rule_notes": [],
                }
            )
            continue
        result = convert(raw, router.phones, router.pc)
        done = entity.entity_id in converted
        if done and result.replaced:
            # It was put back by hand (or the save failed): forget the old copy.
            stale.append(entity.entity_id)
            done = False
        if not result.replaced and not done:
            continue
        state = hass.states.get(entity.entity_id)
        plan = analyse(raw, router.phones, router.pc)
        found.append(
            {
                "rule_ready": plan["ready"] and bool(raw.get("id")),
                "rule_reason": plan["reason"],
                "rule_notes": plan["notes"],
                "rule_keeps": plan.get("keeps_running", True),
                "entity_id": entity.entity_id,
                "name": raw.get("alias") or entity.entity_id,
                "id": raw.get("id"),
                "editable": bool(raw.get("id")),
                "converted": done,
                "enabled": state is not None and state.state == "on",
                "replaced": result.replaced,
                "sends": result.sends,
                "priority": result.priority,
                "kept": result.kept,
                "notes": result.notes,
            }
        )
    for entity_id in stale:
        converted.pop(entity_id, None)
    if stale:
        engine.async_save_prefs()
    return sorted(found, key=lambda a: (a["converted"], str(a["name"]).lower()))


def analyse(raw: dict[str, Any], phones: list[str], pc: str | None) -> dict[str, Any]:
    """Late import: torule imports this module."""
    from .torule import analyse as _analyse

    return _analyse(raw, phones, pc)


PREF = "rule_converted"


def async_prepare(
    hass: HomeAssistant, engine: Any, entity_id: str, priority: str | None
) -> dict[str, Any] | None:
    """Rewrite one automation and keep the original so it can be undone."""
    for entity in automation_entities(hass):
        if entity.entity_id != entity_id:
            continue
        raw = getattr(entity, "raw_config", None)
        if not isinstance(raw, dict) or not raw.get("id"):
            return None
        result = convert(raw, engine.router.phones, engine.router.pc, priority)
        if not result.replaced:
            return None
        engine.prefs.setdefault("converted", {})[entity_id] = copy.deepcopy(raw)
        engine.async_save_prefs()
        return {"id": raw["id"], "config": result.config, "replaced": result.replaced}
    return None
