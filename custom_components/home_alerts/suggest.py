"""Suggest useful alert checks for a device's entities."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    COND_ABOVE,
    COND_BELOW,
    COND_EVENT,
    COND_STATE,
    COND_UNAVAILABLE,
    CONF_CONDITION,
    CONF_ENTITY_ID,
    CONF_FOR_MINUTES,
    CONF_MESSAGE,
    CONF_PRIORITY,
    CONF_VALUE,
)


@dataclass(frozen=True)
class Template:
    """One kind of alert worth suggesting."""

    kind: str
    label: str
    condition: str
    value: Any
    for_minutes: int
    priority: str
    message: str


@dataclass
class Suggestion:
    """A suggested check for one entity."""

    entity_id: str
    name: str
    template: Template
    check: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        """Stable id used in the selection list."""
        return f"{self.entity_id}|{self.template.kind}"

    @property
    def priority(self) -> str:
        """Default priority of the suggestion."""
        return self.template.priority

    @property
    def label(self) -> str:
        """Text shown in the selection list."""
        return f"{self.name}: {self.template.label} ({self.template.priority})"


def _t(kind: str, label: str, cond: str, value: Any, minutes: int, prio: str, msg: str) -> Template:
    return Template(kind, label, cond, value, minutes, prio, msg)


# (domain, device_class) -> templates. device_class None matches any entity of the domain.
TEMPLATES: dict[tuple[str, str | None], list[Template]] = {
    ("binary_sensor", "moisture"): [
        _t("leak", "Water detected", COND_STATE, "on", 0, "critical", "{name}: water detected")
    ],
    ("binary_sensor", "smoke"): [
        _t("smoke", "Smoke detected", COND_STATE, "on", 0, "critical", "{name}: smoke detected")
    ],
    ("binary_sensor", "gas"): [
        _t("gas", "Gas detected", COND_STATE, "on", 0, "critical", "{name}: gas detected")
    ],
    ("binary_sensor", "carbon_monoxide"): [
        _t("co", "Carbon monoxide", COND_STATE, "on", 0, "critical", "{name}: carbon monoxide")
    ],
    ("binary_sensor", "safety"): [
        _t("unsafe", "Unsafe", COND_STATE, "on", 0, "urgent", "{name}: unsafe")
    ],
    ("binary_sensor", "tamper"): [
        _t("tamper", "Tampering", COND_STATE, "on", 0, "urgent", "{name}: tampering detected")
    ],
    ("binary_sensor", "problem"): [
        _t("problem", "Problem", COND_STATE, "on", 5, "normal", "{name}: problem")
    ],
    ("binary_sensor", "battery"): [
        _t("battery_low", "Battery low", COND_STATE, "on", 0, "info", "{name}: battery low")
    ],
    ("binary_sensor", "connectivity"): [
        _t(
            "disconnected",
            "Disconnected 15 min",
            COND_STATE,
            "off",
            15,
            "normal",
            "{name}: disconnected",
        )
    ],
    **{
        ("binary_sensor", cls): [
            _t(
                "left_open",
                "Left open 10 min",
                COND_STATE,
                "on",
                10,
                "normal",
                "{name} has been open for 10 minutes",
            )
        ]
        for cls in ("door", "window", "garage_door", "opening")
    },
    ("sensor", "battery"): [
        _t(
            "battery_below",
            "Battery below 20 %",
            COND_BELOW,
            20,
            0,
            "info",
            "{name}: battery at {state}{unit}",
        )
    ],
    ("sensor", "carbon_dioxide"): [
        _t(
            "co2_high",
            "CO2 above 1200",
            COND_ABOVE,
            1200,
            10,
            "normal",
            "{name}: CO2 at {state}{unit}, open a window",
        )
    ],
    ("lock", None): [
        _t("jammed", "Jammed", COND_STATE, "jammed", 0, "urgent", "{name} is jammed"),
        _t(
            "unlocked",
            "Unlocked 10 min",
            COND_STATE,
            "unlocked",
            10,
            "normal",
            "{name} has been unlocked for 10 minutes",
        ),
    ],
    ("cover", "garage"): [
        _t(
            "garage_open",
            "Open 15 min",
            COND_STATE,
            "open",
            15,
            "normal",
            "{name} has been open for 15 minutes",
        )
    ],
    ("alarm_control_panel", None): [
        _t(
            "triggered",
            "Alarm triggered",
            COND_STATE,
            "triggered",
            0,
            "critical",
            "{name}: ALARM TRIGGERED",
        )
    ],
    ("vacuum", None): [
        _t("vacuum_error", "Error", COND_STATE, "error", 0, "normal", "{name} needs help")
    ],
    ("event", "doorbell"): [
        _t("doorbell", "Doorbell pressed", COND_EVENT, None, 0, "urgent", "Someone is at the door")
    ],
    ("update", None): [
        _t("update", "Update available", COND_STATE, "on", 0, "info", "{name}: update available")
    ],
}

OFFLINE = _t(
    "offline",
    "Offline 30 min",
    COND_UNAVAILABLE,
    None,
    30,
    "normal",
    "{name} has been offline for 30 minutes",
)

# Diagnostic entities are hidden unless they are one of these, because the
# useful health signals (battery, problem, connectivity) usually live there.
DIAGNOSTIC_ALLOWED = {
    ("binary_sensor", "battery"),
    ("binary_sensor", "problem"),
    ("binary_sensor", "connectivity"),
    ("sensor", "battery"),
    ("update", None),
}


def _device_class(hass: HomeAssistant, entry: er.RegistryEntry) -> str | None:
    if entry.device_class or entry.original_device_class:
        return entry.device_class or entry.original_device_class
    state = hass.states.get(entry.entity_id)
    return state.attributes.get("device_class") if state else None


def entity_name(hass: HomeAssistant, entity_id: str) -> str:
    """Friendly name of an entity, falling back to its id."""
    state = hass.states.get(entity_id)
    if state and state.name:
        return state.name
    entry = er.async_get(hass).async_get(entity_id)
    if entry and (entry.name or entry.original_name):
        return entry.name or entry.original_name or entity_id
    return entity_id


def make_check(entity_id: str, template: Template) -> dict[str, Any]:
    """Turn a template into a stored check."""
    return {
        CONF_ENTITY_ID: entity_id,
        CONF_CONDITION: template.condition,
        CONF_VALUE: template.value,
        CONF_FOR_MINUTES: template.for_minutes,
        CONF_MESSAGE: template.message,
        CONF_PRIORITY: template.priority,
    }


def async_suggest(hass: HomeAssistant, device_id: str, show_all: bool = False) -> list[Suggestion]:
    """Return suggestions for a device, most important first."""
    registry = er.async_get(hass)
    entries = [
        e
        for e in er.async_entries_for_device(registry, device_id)
        if not e.disabled_by and (show_all or not e.hidden_by)
    ]
    suggestions: list[Suggestion] = []
    offline_entity: str | None = None
    for entry in sorted(entries, key=lambda e: e.entity_id):
        domain = entry.domain
        device_class = _device_class(hass, entry)
        if entry.entity_category is EntityCategory.CONFIG and not show_all:
            continue
        if entry.entity_category is EntityCategory.DIAGNOSTIC and not show_all:
            key = (domain, device_class) if (domain, device_class) in TEMPLATES else (domain, None)
            if key not in DIAGNOSTIC_ALLOWED:
                continue
        templates = TEMPLATES.get((domain, device_class)) or TEMPLATES.get((domain, None)) or []
        name = entity_name(hass, entry.entity_id)
        for template in templates:
            suggestions.append(
                Suggestion(entry.entity_id, name, template, make_check(entry.entity_id, template))
            )
        if (
            offline_entity is None
            and entry.entity_category is None
            and domain not in ("update", "event", "button", "scene")
        ):
            offline_entity = entry.entity_id
    if offline_entity:
        name = entity_name(hass, offline_entity)
        suggestions.append(
            Suggestion(offline_entity, name, OFFLINE, make_check(offline_entity, OFFLINE))
        )
    order = {"critical": 0, "urgent": 1, "normal": 2, "info": 3}
    suggestions.sort(key=lambda s: (order[s.priority], s.name))
    return suggestions


def all_devices(hass: HomeAssistant) -> list[dr.DeviceEntry]:
    """Every device entry (newer Home Assistant iterates entries, older ones keys)."""
    devices = dr.async_get(hass).devices
    first = next(iter(devices), None)
    if first is None or isinstance(first, dr.DeviceEntry):
        return list(devices)
    return list(devices.values())


def async_uncovered(hass: HomeAssistant, entry: Any) -> list[Suggestion]:
    """Critical and urgent suggestions across the home that no rule covers yet."""
    covered: set[tuple[str, str, str]] = set()
    for sub in entry.subentries.values():
        for check in sub.data.get("checks", []):
            covered.add((check[CONF_ENTITY_ID], check[CONF_CONDITION], str(check.get(CONF_VALUE))))
    found: list[Suggestion] = []
    for device in all_devices(hass):
        if device.disabled_by or device.entry_type is not None:
            continue
        for sug in async_suggest(hass, device.id):
            key = (sug.entity_id, sug.check[CONF_CONDITION], str(sug.check[CONF_VALUE]))
            if sug.priority in ("critical", "urgent") and key not in covered:
                found.append(sug)
    order = {"critical": 0, "urgent": 1}
    found.sort(key=lambda s: (order[s.priority], s.name))
    return found
