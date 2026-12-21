"""Recommended alerts for the whole home, grouped by category, installable in one go."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant

from .conditions import describe
from .const import (
    COND_EVENT,
    CONF_CHECKS,
    CONF_CLEAR,
    CONF_CONDITION,
    CONF_COOLDOWN,
    CONF_DESTINATIONS,
    CONF_ENTITY_ID,
    CONF_GROUP,
    CONF_PRIORITY,
    CONF_TITLE,
    CONF_VALUE,
    DEFAULT_COOLDOWN,
    DEST_SMART,
    PRIORITY_RANK,
    SUBENTRY_RULE,
)
from .group import (
    CONF_EXCLUDE_LABELS,
    CONF_KIND,
    CONF_THRESHOLD,
    GROUP_BATTERY,
    GROUP_OFFLINE,
    default_exclude_labels,
    resolve_group,
)
from .naming import (
    CATEGORIES,
    CONF_CATEGORY,
    KIND_CATEGORY,
    alert_title,
    details,
    rule_title,
)
from .suggest import Suggestion, all_devices, async_suggest

GROUP_DETAIL_LIMIT = 300

# Covered by the whole-home rules instead of one suggestion per device.
GROUP_KINDS_REPLACED = {"battery_low", "battery_below", "offline"}

GROUP_RECOMMENDATIONS: dict[str, dict[str, Any]] = {
    "group:battery": {
        "title": "Any battery below 20 %",
        "icon": "mdi:battery-alert-variant-outline",
        "description": "One rule for every battery in the home, including new devices.",
        "priority": "info",
        "group": {CONF_KIND: GROUP_BATTERY, CONF_THRESHOLD: 20, "for_minutes": 0},
        "default": True,
    },
    "group:offline": {
        "title": "Any device offline for 30 minutes",
        "icon": "mdi:lan-disconnect",
        "description": "Label devices that are often off 'intentionally_offline' first, "
        "or this gets noisy.",
        "priority": "normal",
        "group": {CONF_KIND: GROUP_OFFLINE, CONF_THRESHOLD: 20, "for_minutes": 30},
        "default": False,
    },
}


def _covered(entry: ConfigEntry) -> tuple[set[tuple[str, str, str]], set[str]]:
    checks: set[tuple[str, str, str]] = set()
    groups: set[str] = set()
    for sub in entry.subentries.values():
        for check in sub.data.get(CONF_CHECKS, []):
            checks.add((check[CONF_ENTITY_ID], check[CONF_CONDITION], str(check.get(CONF_VALUE))))
        if sub.data.get(CONF_GROUP):
            groups.add(sub.data[CONF_GROUP][CONF_KIND])
    return checks, groups


def _all_suggestions(hass: HomeAssistant) -> list[Suggestion]:
    found: list[Suggestion] = []
    for device in all_devices(hass):
        if device.disabled_by or device.entry_type is not None:
            continue
        found.extend(async_suggest(hass, device.id))
    return found


def _dismissed(entry: ConfigEntry) -> set[str]:
    engine = getattr(entry, "runtime_data", None)
    return set(engine.prefs.get("dismissed", [])) if engine is not None else set()


def async_recommendations(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Everything worth adding that is not set up yet, by category."""
    covered, groups = _covered(entry)
    dismissed = _dismissed(entry)
    hidden: list[dict[str, Any]] = []
    by_category: dict[str, list[dict[str, Any]]] = {key: [] for key in CATEGORIES}
    for sug in _all_suggestions(hass):
        kind = sug.template.kind
        if kind in GROUP_KINDS_REPLACED:
            continue
        key = (sug.entity_id, sug.check[CONF_CONDITION], str(sug.check[CONF_VALUE]))
        if key in covered:
            continue
        info = details(hass, sug.entity_id)
        item = {
            "key": sug.key,
            "name": alert_title(sug.template.label, info),
            "subtitle": f"{info['sensor']} · {sug.entity_id}",
            "entity_id": sug.entity_id,
            "label": sug.template.label,
            "priority": sug.priority,
            "when": describe(sug.check),
            "message": sug.check.get("message"),
            "details": info,
            # Pre-tick the important ones; updates and info stay opt-in.
            "default": PRIORITY_RANK[sug.priority] >= PRIORITY_RANK["normal"],
        }
        if sug.key in dismissed:
            hidden.append({**item, "kind": "alert"})
            continue
        by_category[KIND_CATEGORY.get(kind, "other")].append(item)
    categories = []
    for cat_id, (title, icon) in CATEGORIES.items():
        items = sorted(
            by_category[cat_id], key=lambda i: (-PRIORITY_RANK[i["priority"]], i["name"])
        )
        if items:
            categories.append({"id": cat_id, "title": title, "icon": icon, "items": items})
    exclude = default_exclude_labels(hass)
    group_recs = []
    for rec_id, rec in GROUP_RECOMMENDATIONS.items():
        if rec["group"][CONF_KIND] in groups:
            continue
        cfg = {**rec["group"], CONF_EXCLUDE_LABELS: exclude}
        checks = resolve_group(hass, cfg)
        if checks:
            item = {
                "key": rec_id,
                "title": rec["title"],
                "name": rec["title"],
                "icon": rec["icon"],
                "description": rec["description"],
                "priority": rec["priority"],
                "count": len(checks),
                "default": rec["default"],
                "entities": [
                    {**details(hass, c[CONF_ENTITY_ID]), "when": describe(c)}
                    for c in checks[:GROUP_DETAIL_LIMIT]
                ],
            }
            if rec_id in dismissed:
                hidden.append({**item, "kind": "group", "subtitle": rec["description"]})
                continue
            group_recs.append(item)
    return {"groups": group_recs, "categories": categories, "dismissed": hidden}


def async_dismiss(entry: ConfigEntry, key: str, dismissed: bool) -> None:
    """Hide a recommendation, or bring it back."""
    engine = entry.runtime_data
    keys: list[str] = engine.prefs.setdefault("dismissed", [])
    if dismissed and key not in keys:
        keys.append(key)
    elif not dismissed and key in keys:
        keys.remove(key)
    engine.async_save_prefs()


def _rule_data(title: str, checks: list[dict[str, Any]], priority: str) -> dict[str, Any]:
    all_events = all(c[CONF_CONDITION] == COND_EVENT for c in checks) if checks else False
    return {
        CONF_TITLE: title,
        CONF_PRIORITY: priority,
        CONF_DESTINATIONS: [DEST_SMART],
        CONF_COOLDOWN: 1 if all_events else DEFAULT_COOLDOWN,
        CONF_CLEAR: True,
        CONF_CHECKS: checks,
    }


def async_install(hass: HomeAssistant, entry: ConfigEntry, keys: list[str]) -> dict[str, int]:
    """Add the chosen recommendations: one rule per category, merged into an existing one."""
    wanted = set(keys)
    added_checks = 0
    added_rules = 0
    exclude = default_exclude_labels(hass)
    pending: list[tuple[str, dict[str, Any], str | None]] = []

    for rec_id, rec in GROUP_RECOMMENDATIONS.items():
        if rec_id in wanted:
            data = _rule_data(rec["title"], [], rec["priority"])
            data[CONF_GROUP] = {**rec["group"], CONF_EXCLUDE_LABELS: exclude}
            data[CONF_CATEGORY] = "maintenance"
            pending.append((rec["title"], data, f"recommended_{rec_id}"))

    covered, _ = _covered(entry)
    per_category: dict[str, list[dict[str, Any]]] = {}
    for sug in _all_suggestions(hass):
        if sug.key not in wanted or sug.template.kind in GROUP_KINDS_REPLACED:
            continue
        key = (sug.entity_id, sug.check[CONF_CONDITION], str(sug.check[CONF_VALUE]))
        if key in covered:
            continue
        covered.add(key)
        per_category.setdefault(KIND_CATEGORY.get(sug.template.kind, "other"), []).append(
            dict(sug.check)
        )

    existing = {sub.unique_id: sub for sub in entry.subentries.values() if sub.unique_id}
    for cat_id, checks in per_category.items():
        unique_id = f"recommended_{cat_id}"
        added_checks += len(checks)
        if unique_id in existing:
            sub = existing[unique_id]
            merged = [*sub.data[CONF_CHECKS], *checks]
            # Keep a title the user changed; refresh the one we generated.
            auto = sub.title in (
                rule_title(hass, cat_id, sub.data[CONF_CHECKS]),
                CATEGORIES[cat_id][0],
            )
            title = rule_title(hass, cat_id, merged) if auto else sub.title
            hass.config_entries.async_update_subentry(
                entry,
                sub,
                title=title,
                data={**sub.data, CONF_CHECKS: merged, CONF_TITLE: title, CONF_CATEGORY: cat_id},
            )
            continue
        title = rule_title(hass, cat_id, checks)
        priority = max((c[CONF_PRIORITY] for c in checks), key=PRIORITY_RANK.__getitem__)
        data = _rule_data(title, checks, priority)
        data[CONF_CATEGORY] = cat_id
        pending.append((title, data, unique_id))

    for title, data, unique_id in pending:
        if unique_id in existing:
            continue
        hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                data=data, subentry_type=SUBENTRY_RULE, title=title, unique_id=unique_id
            ),
        )
        added_rules += 1
    return {"rules": added_rules, "alerts": added_checks}
