"""Turn a notification automation into a Home Alerts rule.

Possible when the automation's logic fits a rule: state, numeric or event-entity
triggers, no conditions, one fixed message. The rule takes over the notifications
to Home Alerts' devices; everything else (speakers, overlays, other people's
phones) stays in the automation, which is switched off if nothing is left.
"""

from __future__ import annotations

import copy
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant

from .const import (
    COND_ABOVE,
    COND_BELOW,
    COND_EVENT,
    COND_STATE,
    CONF_CHECKS,
    CONF_CLEAR,
    CONF_CONDITION,
    CONF_COOLDOWN,
    CONF_DESTINATIONS,
    CONF_ENTITY_ID,
    CONF_FOR_MINUTES,
    CONF_MESSAGE,
    CONF_PRIORITY,
    CONF_TITLE,
    CONF_VALUE,
    DEST_IN_APP,
    DEST_SMART,
    PRIORITY_RANK,
    SUBENTRY_RULE,
)
from .convert import IN_APP_SERVICES, SEND_ACTION, _action, _priority_of, automation_entities
from .naming import CONF_CATEGORY, infer_category

PREF = "rule_converted"
# Steps that do nothing on their own: an automation left with only these is switched off.
_INERT = {"variables", "condition", "delay", "wait_template", "wait_for_trigger", "stop"}


def _seconds(value: Any) -> float | None:
    if value in (None, "", 0):
        return 0
    if isinstance(value, dict):
        return (
            float(value.get("days", 0)) * 86400
            + float(value.get("hours", 0)) * 3600
            + float(value.get("minutes", 0)) * 60
            + float(value.get("seconds", 0))
        )
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and "{" not in value:
        parts = [float(p) for p in value.split(":")]
        while len(parts) < 3:
            parts.insert(0, 0)
        return parts[-3] * 3600 + parts[-2] * 60 + parts[-1]
    return None


class _Collector:
    """Splits the actions into notification steps (for the rule) and the rest."""

    def __init__(self, ours: set[str]) -> None:
        self.ours = ours
        self.notes: list[str] = []
        self.messages: list[str] = []
        self.titles: list[str] = []
        self.priorities: list[str] = []
        self.destinations: set[str] = set()
        self.problem: str | None = None

    def take(self, step: dict[str, Any]) -> bool:
        """True when the step is a notification the rule replaces."""
        action = _action(step)
        if action is None or step.get("enabled") is False:
            return False
        data = step.get("data") if isinstance(step.get("data"), dict) else {}
        if action == SEND_ACTION:
            self._add(data, data.get("priority") or "normal", data.get("destinations"))
            return True
        if action in IN_APP_SERVICES:
            self._add(data, "normal", [DEST_IN_APP])
            return True
        if action in self.ours:
            self._add(data, _priority_of(data), [DEST_SMART])
            extra = data.get("data") if isinstance(data.get("data"), dict) else {}
            if extra.get("actions"):
                self.notes.append("Notification buttons are not kept by rules.")
            return True
        return False

    def _add(self, data: dict[str, Any], priority: str, destinations: Any) -> None:
        message = str(data.get("message") or "")
        if "{{" in message or "{%" in message:
            self.problem = "its message is a template"
        self.messages.append(message)
        if data.get("title"):
            self.titles.append(str(data["title"]))
        self.priorities.append(priority if priority in PRIORITY_RANK else "normal")
        for dest in destinations or [DEST_SMART]:
            self.destinations.add(DEST_IN_APP if dest == DEST_IN_APP else DEST_SMART)

    def walk(self, steps: Any) -> Any:
        """Return the steps without the notifications, or None if nothing is left."""
        if isinstance(steps, dict):
            steps = [steps]
        if not isinstance(steps, list):
            return steps
        kept = []
        for step in steps:
            if not isinstance(step, dict):
                kept.append(step)
                continue
            if self.take(step):
                continue
            if step.get("condition") == "trigger" or (
                "choose" in step
                and "trigger" in str(step.get("choose"))
                and "condition" in str(step.get("choose"))
            ):
                self.problem = "it does different things for different triggers"
            new = dict(step)
            for key in ("sequence", "parallel", "then", "else", "default"):
                if key in new:
                    new[key] = self.walk(new[key]) or []
            if isinstance(new.get("choose"), list):
                new["choose"] = [
                    {**o, "sequence": self.walk(o.get("sequence", [])) or []}
                    if isinstance(o, dict)
                    else o
                    for o in new["choose"]
                ]
            if isinstance(new.get("repeat"), dict):
                new["repeat"] = {
                    **new["repeat"],
                    "sequence": self.walk(new["repeat"].get("sequence", [])) or [],
                }
            if _empty(new):
                continue
            kept.append(new)
        return kept


def _empty(step: dict[str, Any]) -> bool:
    """A container step whose children are all gone."""
    if "parallel" in step:
        return not step["parallel"]
    if "sequence" in step and len(step) <= 3 and not _action(step):
        return not step["sequence"]
    return False


def _meaningful(steps: list[Any]) -> bool:
    for step in steps:
        if not isinstance(step, dict):
            return True
        if step.get("enabled") is False:
            continue
        if not (set(step) & _INERT) or _action(step):
            return True
    return False


def _checks(triggers: list[Any]) -> tuple[list[dict[str, Any]], str | None, list[str]]:
    checks: list[dict[str, Any]] = []
    notes: list[str] = []
    for trigger in triggers:
        if not isinstance(trigger, dict) or trigger.get("enabled") is False:
            continue
        kind = trigger.get("trigger", trigger.get("platform"))
        entities = trigger.get("entity_id")
        entities = [entities] if isinstance(entities, str) else entities
        if not isinstance(entities, list) or not entities:
            return [], f"a {kind or 'custom'} trigger has no entity", notes
        if trigger.get("attribute") or trigger.get("value_template"):
            return [], "a trigger watches an attribute or a template", notes
        seconds = _seconds(trigger.get("for"))
        if seconds is None:
            return [], "a trigger's duration is a template", notes
        minutes = round(seconds / 60)
        if seconds and seconds % 60:
            notes.append(
                f"Rules count whole minutes: 'for {int(seconds)} s' becomes {minutes} min."
            )
        if kind == "state":
            to = trigger.get("to")
            if to is None and all(e.startswith("event.") for e in entities):
                condition, value = COND_EVENT, None
            elif isinstance(to, str) and to and "{" not in to:
                condition, value = COND_STATE, to
            else:
                return [], "a state trigger has no single 'to' state", notes
            if trigger.get("from") not in (None, []):
                notes.append("The 'from' state is not needed: the rule alerts on the change to it.")
        elif kind == "numeric_state":
            above, below = trigger.get("above"), trigger.get("below")
            if (above is None) == (below is None) or not isinstance(above or below, (int, float)):
                return [], "a numeric trigger needs exactly one fixed 'above' or 'below'", notes
            condition, value = (COND_ABOVE, above) if above is not None else (COND_BELOW, below)
        else:
            return [], f"it uses a {kind or 'custom'} trigger", notes
        checks += [
            {
                CONF_ENTITY_ID: entity,
                CONF_CONDITION: condition,
                CONF_VALUE: value,
                CONF_FOR_MINUTES: 0 if condition == COND_EVENT else minutes,
            }
            for entity in entities
        ]
    if not checks:
        return [], "it has no trigger", notes
    return checks, None, notes


def analyse(raw: dict[str, Any], phones: list[str], pc: str | None) -> dict[str, Any]:
    """Can this automation become a rule, and what would it look like."""
    ours = {f"notify.{p}" for p in phones} | ({f"notify.{pc}"} if pc else set())
    triggers = raw.get("triggers", raw.get("trigger")) or []
    triggers = [triggers] if isinstance(triggers, dict) else triggers
    conditions = raw.get("conditions", raw.get("condition")) or []
    collector = _Collector(ours)
    actions_key = "actions" if "actions" in raw else "action"
    remaining = collector.walk(copy.deepcopy(raw.get(actions_key, [])))
    result: dict[str, Any] = {"ready": False, "reason": None, "notes": []}
    if not collector.messages:
        result["reason"] = "it sends no notification to your phones or PC"
        return result
    checks, reason, notes = _checks(triggers)
    if conditions:
        reason = reason or "it has conditions"
    reason = reason or collector.problem
    if len(set(collector.messages)) > 1:
        reason = reason or "it sends different messages"
    if reason:
        result["reason"] = reason
        return result
    priority = max(collector.priorities, key=PRIORITY_RANK.__getitem__)
    message = collector.messages[0]
    for check in checks:
        check[CONF_MESSAGE] = message
        check[CONF_PRIORITY] = priority
    title = collector.titles[0] if collector.titles else str(raw.get("alias") or "Alert")
    destinations = sorted(collector.destinations, key=[DEST_SMART, DEST_IN_APP].index)
    new_config = copy.deepcopy(raw)
    new_config[actions_key] = remaining
    keep_on = _meaningful(remaining)
    result.update(
        {
            "ready": True,
            "notes": notes + collector.notes,
            "rule": {
                CONF_TITLE: title,
                CONF_PRIORITY: priority,
                CONF_DESTINATIONS: destinations,
                # The automation alerted every time; keep that, without floods.
                CONF_COOLDOWN: 1,
                CONF_CLEAR: False,
                CONF_CHECKS: checks,
            },
            "automation": new_config,
            "keeps_running": keep_on,
        }
    )
    return result


def _find(hass: HomeAssistant, entity_id: str) -> dict[str, Any] | None:
    for entity in automation_entities(hass):
        if entity.entity_id == entity_id:
            raw = getattr(entity, "raw_config", None)
            return raw if isinstance(raw, dict) else None
    return None


def async_to_rule(
    hass: HomeAssistant, entry: ConfigEntry, entity_id: str, priority: str | None
) -> dict[str, Any] | None:
    """Create the rule; return the automation to save and whether to switch it off."""
    engine = entry.runtime_data
    raw = _find(hass, entity_id)
    if raw is None or not raw.get("id"):
        return None
    plan = analyse(raw, engine.router.phones, engine.router.pc)
    if not plan["ready"]:
        return {"error": plan["reason"]}
    rule = plan["rule"]
    if priority in PRIORITY_RANK:
        rule[CONF_PRIORITY] = priority
        for check in rule[CONF_CHECKS]:
            check[CONF_PRIORITY] = priority
    rule[CONF_CATEGORY] = infer_category(hass, rule)
    sub = ConfigSubentry(
        data=rule,
        subentry_type=SUBENTRY_RULE,
        title=rule[CONF_TITLE],
        unique_id=f"from_{entity_id}",
    )
    state = hass.states.get(entity_id)
    engine.prefs.setdefault(PREF, {})[entity_id] = {
        "config": copy.deepcopy(raw),
        "rule_id": sub.subentry_id,
        "was_on": state is not None and state.state == "on",
    }
    engine.async_save_prefs()
    hass.config_entries.async_add_subentry(entry, sub)
    return {
        "id": raw["id"],
        "config": plan["automation"],
        "turn_off": not plan["keeps_running"],
        "rule_id": sub.subentry_id,
        "notes": plan["notes"],
    }


def async_undo_rule(hass: HomeAssistant, entry: ConfigEntry, entity_id: str) -> dict | None:
    """Delete the rule; return the original automation to save, and whether to turn it on."""
    engine = entry.runtime_data
    saved = engine.prefs.get(PREF, {}).pop(entity_id, None)
    if not saved:
        return None
    engine.async_save_prefs()
    if saved["rule_id"] in entry.subentries:
        hass.config_entries.async_remove_subentry(entry, saved["rule_id"])
    return {"id": saved["config"]["id"], "config": saved["config"], "turn_on": saved["was_on"]}
