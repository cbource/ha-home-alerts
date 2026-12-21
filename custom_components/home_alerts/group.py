"""Group rules: one rule that covers many entities (all batteries, any device offline)."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from .const import (
    COND_BELOW,
    COND_STATE,
    COND_UNAVAILABLE,
    CONF_CONDITION,
    CONF_ENTITY_ID,
    CONF_FOR_MINUTES,
    CONF_MESSAGE,
    CONF_VALUE,
    DOMAIN,
)

GROUP_BATTERY = "battery_low"
GROUP_OFFLINE = "offline"
GROUP_KINDS = [GROUP_BATTERY, GROUP_OFFLINE]

CONF_KIND = "kind"
CONF_THRESHOLD = "threshold"
CONF_AREAS = "areas"
CONF_LABELS = "labels"
CONF_EXCLUDE_LABELS = "exclude_labels"
CONF_INCLUDE_ENTITIES = "include_entities"
CONF_EXCLUDE_ENTITIES = "exclude_entities"

DEFAULT_EXCLUDE_LABEL = "intentionally_offline"

# Entity domains that never make a good "is this device alive" signal.
_NOT_ALIVE_SIGNAL = {"update", "event", "button", "scene", "script", "automation", "notify"}


def default_exclude_labels(hass: HomeAssistant) -> list[str]:
    """Pre-select the 'intentionally offline' label when the home has one."""
    labels = lr.async_get(hass)
    return [DEFAULT_EXCLUDE_LABEL] if labels.async_get_label(DEFAULT_EXCLUDE_LABEL) else []


def _allowed(entry: er.RegistryEntry, device: dr.DeviceEntry | None, cfg: dict[str, Any]) -> bool:
    if entry.disabled_by or entry.platform == DOMAIN:
        return False
    if device is not None and (device.disabled_by or device.entry_type is not None):
        # Service "devices" (weather, sun, our own rules…) are not hardware.
        return False
    labels = set(entry.labels) | (set(device.labels) if device else set())
    if set(cfg.get(CONF_EXCLUDE_LABELS) or []) & labels:
        return False
    wanted_labels = set(cfg.get(CONF_LABELS) or [])
    if wanted_labels and not wanted_labels & labels:
        return False
    areas = set(cfg.get(CONF_AREAS) or [])
    area = entry.area_id or (device.area_id if device else None)
    return not (areas and area not in areas)


def _check(entity_id: str, condition: str, value: Any, minutes: int, message: str) -> dict:
    return {
        "key": entity_id,
        CONF_ENTITY_ID: entity_id,
        CONF_CONDITION: condition,
        CONF_VALUE: value,
        CONF_FOR_MINUTES: minutes,
        CONF_MESSAGE: message,
    }


def resolve_group(hass: HomeAssistant, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the checks a group rule stands for right now.

    Entities removed by hand never come back; entities added by hand are always watched.
    """
    excluded = set(cfg.get(CONF_EXCLUDE_ENTITIES) or [])
    checks = [c for c in _resolve(hass, cfg) if c[CONF_ENTITY_ID] not in excluded]
    present = {c[CONF_ENTITY_ID] for c in checks}
    minutes = int(cfg.get(CONF_FOR_MINUTES) or 0)
    for entity_id in cfg.get(CONF_INCLUDE_ENTITIES) or []:
        if entity_id in present or entity_id in excluded:
            continue
        present.add(entity_id)
        if cfg[CONF_KIND] == GROUP_BATTERY:
            if entity_id.startswith("binary_sensor."):
                checks.append(_check(entity_id, COND_STATE, "on", minutes, "{name}: battery low"))
            else:
                checks.append(
                    _check(
                        entity_id,
                        COND_BELOW,
                        cfg.get(CONF_THRESHOLD, 20),
                        minutes,
                        "{name}: battery at {state}{unit}",
                    )
                )
        else:
            checks.append(
                _check(
                    entity_id,
                    COND_UNAVAILABLE,
                    None,
                    minutes,
                    "{name} has been offline for " + str(minutes) + " minutes",
                )
            )
    return sorted(checks, key=lambda c: c[CONF_ENTITY_ID])


def _resolve(hass: HomeAssistant, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    minutes = int(cfg.get(CONF_FOR_MINUTES) or 0)
    checks: list[dict[str, Any]] = []

    if cfg[CONF_KIND] == GROUP_BATTERY:
        threshold = cfg.get(CONF_THRESHOLD, 20)
        for entry in ent_reg.entities.values():
            device_class = entry.device_class or entry.original_device_class
            if device_class != "battery" or entry.domain not in ("sensor", "binary_sensor"):
                continue
            device = dev_reg.async_get(entry.device_id) if entry.device_id else None
            if not _allowed(entry, device, cfg):
                continue
            if entry.domain == "sensor":
                checks.append(
                    _check(
                        entry.entity_id,
                        COND_BELOW,
                        threshold,
                        minutes,
                        "{name}: battery at {state}{unit}",
                    )
                )
            else:
                checks.append(
                    _check(entry.entity_id, COND_STATE, "on", minutes, "{name}: battery low")
                )
        return sorted(checks, key=lambda c: c[CONF_ENTITY_ID])

    # GROUP_OFFLINE: one representative entity per device.
    per_device: dict[str, er.RegistryEntry] = {}
    for entry in sorted(ent_reg.entities.values(), key=lambda e: e.entity_id):
        if not entry.device_id or entry.device_id in per_device:
            continue
        if entry.entity_category is not None or entry.domain in _NOT_ALIVE_SIGNAL:
            continue
        device = dev_reg.async_get(entry.device_id)
        if device is None or not _allowed(entry, device, cfg):
            continue
        per_device[entry.device_id] = entry
    for device_id, entry in per_device.items():
        device = dev_reg.async_get(device_id)
        name = (device.name_by_user or device.name) if device else None
        message = (
            f"{name} has been offline for {minutes} minutes"
            if name
            else ("{name} has been offline for " + str(minutes) + " minutes")
        )
        checks.append(_check(entry.entity_id, COND_UNAVAILABLE, None, minutes, message))
    return sorted(checks, key=lambda c: c[CONF_ENTITY_ID])


def change_members(cfg: dict[str, Any], entity_id: str, include: bool) -> dict[str, Any]:
    """Add an entity to a group rule, or remove it for good."""
    new = dict(cfg)
    inc = [e for e in new.get(CONF_INCLUDE_ENTITIES) or [] if e != entity_id]
    exc = [e for e in new.get(CONF_EXCLUDE_ENTITIES) or [] if e != entity_id]
    if include:
        inc.append(entity_id)
    else:
        exc.append(entity_id)
    new[CONF_INCLUDE_ENTITIES] = inc
    new[CONF_EXCLUDE_ENTITIES] = exc
    return new
