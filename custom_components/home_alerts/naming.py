"""Categories, explicit names and plain-language details for alerts and rules."""

from __future__ import annotations

from collections import Counter
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .conditions import describe
from .const import (
    COND_BELOW,
    COND_UNAVAILABLE,
    CONF_CONDITION,
    CONF_ENTITY_ID,
    CONF_GROUP,
    CONF_VALUE,
)
from .suggest import OFFLINE, TEMPLATES, Template, _device_class, entity_name

CONF_CATEGORY = "category"

# Category id -> (title, icon). Order is the display order.
CATEGORIES: dict[str, tuple[str, str]] = {
    "safety": ("Safety", "mdi:shield-alert"),
    "security": ("Security", "mdi:shield-home"),
    "openings": ("Doors & windows", "mdi:door-open"),
    "devices": ("Devices & appliances", "mdi:robot-vacuum-alert"),
    "air": ("Air quality", "mdi:air-filter"),
    "maintenance": ("Batteries & connectivity", "mdi:battery-heart-variant"),
    "updates": ("Updates", "mdi:package-up"),
    "other": ("Other", "mdi:bell-outline"),
}
KIND_CATEGORY = {
    "leak": "safety",
    "smoke": "safety",
    "gas": "safety",
    "co": "safety",
    "unsafe": "safety",
    "tamper": "security",
    "triggered": "security",
    "jammed": "security",
    "unlocked": "security",
    "doorbell": "security",
    "garage_open": "security",
    "left_open": "openings",
    "problem": "devices",
    "vacuum_error": "devices",
    "co2_high": "air",
    "disconnected": "maintenance",
    "battery_low": "maintenance",
    "battery_below": "maintenance",
    "offline": "maintenance",
    "update": "updates",
}


def category_info() -> list[dict[str, str]]:
    """Categories in display order, for the page."""
    return [{"id": cid, "title": t, "icon": i} for cid, (t, i) in CATEGORIES.items()]


def template_for(hass: HomeAssistant, check: dict[str, Any]) -> Template | None:
    """The suggestion template a stored check came from, when there is one."""
    entity_id = check[CONF_ENTITY_ID]
    if check[CONF_CONDITION] == COND_UNAVAILABLE:
        return OFFLINE
    entry = er.async_get(hass).async_get(entity_id)
    domain = entity_id.split(".", 1)[0]
    device_class = _device_class(hass, entry) if entry else None
    if entry is None and (state := hass.states.get(entity_id)):
        device_class = state.attributes.get("device_class")
    for template in TEMPLATES.get((domain, device_class), []) + TEMPLATES.get((domain, None), []):
        if template.condition == check[CONF_CONDITION] and str(template.value) == str(
            check.get(CONF_VALUE)
        ):
            return template
    return None


def check_label(hass: HomeAssistant, check: dict[str, Any]) -> str:
    """'Water detected', or the condition in words for custom checks."""
    minutes = check.get("for_minutes") or 0
    if check[CONF_CONDITION] == COND_UNAVAILABLE:
        return f"Offline {minutes} min" if minutes else "Offline"
    if check[CONF_CONDITION] == COND_BELOW and _is_battery(hass, check[CONF_ENTITY_ID]):
        return f"Battery below {check.get(CONF_VALUE)} %"
    template = template_for(hass, check)
    if template is not None:
        return template.label
    return describe(check).capitalize()


def _is_battery(hass: HomeAssistant, entity_id: str) -> bool:
    entry = er.async_get(hass).async_get(entity_id)
    if entry is not None:
        return _device_class(hass, entry) == "battery"
    state = hass.states.get(entity_id)
    return state is not None and state.attributes.get("device_class") == "battery"


def infer_category(hass: HomeAssistant, data: dict[str, Any]) -> str:
    """A rule's category: the stored one, or the most common one of its alerts."""
    if data.get(CONF_CATEGORY) in CATEGORIES:
        return data[CONF_CATEGORY]
    if data.get(CONF_GROUP):
        return "maintenance"
    counts: Counter[str] = Counter()
    for check in data.get("checks", []):
        template = template_for(hass, check)
        counts[KIND_CATEGORY.get(template.kind, "other") if template else "other"] += 1
    return counts.most_common(1)[0][0] if counts else "other"


def _join(labels: list[str], limit: int = 3) -> str:
    unique = list(dict.fromkeys(labels))
    text = ", ".join(unique[:limit])
    return f"{text} +{len(unique) - limit} more" if len(unique) > limit else text


def rule_title(hass: HomeAssistant, category: str, checks: list[dict[str, Any]]) -> str:
    """'Safety: Water detected, Smoke detected'."""
    base = CATEGORIES.get(category, CATEGORIES["other"])[0]
    labels = [check_label(hass, c) for c in checks]
    return f"{base}: {_join(labels)}" if labels else base


def device_rule_title(device: str, labels: list[str]) -> str:
    """'Kitchen leak sensor: Water detected, Battery low'."""
    return f"{device}: {_join(labels)}" if labels else device


def details(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    """Exactly which device and sensor an alert uses, and what it reads now."""
    ent = er.async_get(hass).async_get(entity_id)
    dev = dr.async_get(hass).async_get(ent.device_id) if ent and ent.device_id else None
    area_id = (ent.area_id if ent else None) or (dev.area_id if dev else None)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    state = hass.states.get(entity_id)
    reading = "not loaded"
    if state is not None:
        unit = state.attributes.get("unit_of_measurement") or ""
        reading = f"{state.state} {unit}".strip()
    return {
        "entity_id": entity_id,
        "sensor": entity_name(hass, entity_id),
        "device": (dev.name_by_user or dev.name) if dev else None,
        "model": " ".join(x for x in (dev.manufacturer, dev.model) if x) if dev else None,
        "area": area.name if area else None,
        "integration": ent.platform if ent else domain_of(entity_id),
        "state": reading,
    }


def domain_of(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def where(info: dict[str, Any]) -> str:
    """'Kitchen leak sensor (Kitchen)': the device, and the area when it adds something."""
    name = info.get("device") or info.get("sensor") or info["entity_id"]
    area = info.get("area")
    if area and area.lower() not in name.lower():
        return f"{name} ({area})"
    return name


def alert_title(label: str, info: dict[str, Any]) -> str:
    """'Water detected · Kitchen leak sensor (Kitchen)'."""
    return f"{label} · {where(info)}"
