"""Explicit names, categories and the read-only rule info."""

from __future__ import annotations

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.home_alerts.naming import (
    alert_title,
    check_label,
    details,
    infer_category,
    rule_title,
)
from custom_components.home_alerts.panel import ws_overview, ws_rule
from custom_components.home_alerts.recommend import async_recommendations

from .conftest import check, rule


def _leak(hass: HomeAssistant) -> str:
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    area = ar.async_get(hass).async_create("Utility room")
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "leak")}, name="Leak sensor"
    )
    dr.async_get(hass).async_update_device(device.id, area_id=area.id)
    return (
        er.async_get(hass)
        .async_get_or_create(
            "binary_sensor",
            "test",
            "water",
            device_id=device.id,
            original_device_class="moisture",
            original_name="Water",
        )
        .entity_id
    )


async def test_names_and_categories(hass: HomeAssistant) -> None:
    water = _leak(hass)
    leak_check = check(water)
    assert check_label(hass, leak_check) == "Water detected"
    assert alert_title("Water detected", details(hass, water)) == (
        "Water detected · Leak sensor (Utility room)"
    )
    assert rule_title(hass, "safety", [leak_check]) == "Safety: Water detected"
    assert infer_category(hass, {"checks": [leak_check]}) == "safety"
    assert infer_category(hass, {"checks": [leak_check], "category": "security"}) == "security"
    assert infer_category(hass, {"group": {"kind": "offline"}}) == "maintenance"
    custom = check("sensor.power", "above", "3000")
    assert check_label(hass, custom) == "Above 3000"
    assert infer_category(hass, {"checks": [custom]}) == "other"
    assert infer_category(hass, {"checks": []}) == "other"
    hass.states.async_set("sensor.remote_battery", "15", {"device_class": "battery"})
    assert check_label(hass, check("sensor.remote_battery", "below", 20)) == "Battery below 20 %"
    assert check_label(hass, check("light.x", "unavailable", None, minutes=30)) == "Offline 30 min"
    assert check_label(hass, check("light.x", "unavailable", None)) == "Offline"
    many = [check(f"sensor.x{i}", "above", str(i)) for i in range(5)]
    assert rule_title(hass, "other", many).endswith("+2 more")


async def test_recommendation_names(hass: HomeAssistant, make_entry) -> None:
    water = _leak(hass)
    entry = await make_entry([])
    item = next(
        i
        for c in async_recommendations(hass, entry)["categories"]
        for i in c["items"]
        if i["entity_id"] == water
    )
    assert item["name"] == "Water detected · Leak sensor (Utility room)"
    assert item["subtitle"].endswith(water)


async def test_rule_info(hass: HomeAssistant, make_entry, hass_ws_client) -> None:
    water = _leak(hass)
    hass.states.async_set(water, "on")
    hass.states.async_set("binary_sensor.desktop_screen_lock", "off")
    entry = await make_entry(
        [rule([check(water)], title="Leak"), rule([], title="Batteries", subentry_id="rule2")],
        quiet_start="22:00:00",
        quiet_end="07:00:00",
    )
    # A group rule without matches still explains itself.
    hass.config_entries.async_update_subentry(
        entry,
        entry.subentries["rule2"],
        data={**entry.subentries["rule2"].data, "group": {"kind": "battery_low", "threshold": 15}},
    )
    await hass.async_block_till_done()
    assert await async_setup_component(hass, "websocket_api", {})
    websocket_api.async_register_command(hass, ws_rule)
    websocket_api.async_register_command(hass, ws_overview)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "home_alerts/rule", "rule_id": "rule1"})
    info = (await client.receive_json())["result"]
    assert info["category"] == "safety" and info["count"] == 1
    text = " ".join(info["summary"])
    assert "Watches 1 sensor" in text and "phone (mobile_app_phone)" in text
    assert "Gets through during quiet hours (22:00 to 07:00)" in text
    assert "repeat every 5 min" in text
    first = info["checks"][0]
    assert first["label"] == "Water detected" and first["area"] == "Utility room"
    assert first["status"] == "alerting"

    await client.send_json_auto_id({"type": "home_alerts/rule", "rule_id": "rule2"})
    info = (await client.receive_json())["result"]
    assert info["group"] and info["category"] == "maintenance"
    assert "below 15 %" in info["summary"][0]

    await client.send_json_auto_id({"type": "home_alerts/rule", "rule_id": "nope"})
    assert (await client.receive_json())["error"]["code"] == "not_found"

    await client.send_json_auto_id({"type": "home_alerts/overview"})
    overview = (await client.receive_json())["result"]
    assert {r["category"] for r in overview["rules"]} == {"safety", "maintenance"}
    assert overview["categories"][0]["id"] == "safety"


async def test_group_add_and_remove(hass: HomeAssistant, make_entry, hass_ws_client) -> None:
    from custom_components.home_alerts.group import resolve_group
    from custom_components.home_alerts.panel import ws_group_member

    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    reg = er.async_get(hass)
    ids = []
    for name in ("a", "b"):
        dev = dr.async_get(hass).async_get_or_create(
            config_entry_id=owner.entry_id, identifiers={("test", name)}, name=f"Sensor {name}"
        )
        ids.append(
            reg.async_get_or_create(
                "sensor", "test", f"batt_{name}", device_id=dev.id, original_device_class="battery"
            ).entity_id
        )
    cfg = {"kind": "battery_low", "threshold": 20}
    extra_bin = "binary_sensor.old_remote_low"
    extra_num = "sensor.old_remote_level"
    checks = resolve_group(
        hass,
        {**cfg, "exclude_entities": [ids[0]], "include_entities": [extra_bin, extra_num, ids[1]]},
    )
    by_id = {c["entity_id"]: c for c in checks}
    assert set(by_id) == {ids[1], extra_bin, extra_num}
    assert by_id[extra_bin]["condition"] == "state" and by_id[extra_num]["value"] == 20
    offline = resolve_group(
        hass, {"kind": "offline", "for_minutes": 5, "include_entities": ["light.x"]}
    )
    assert any(c["entity_id"] == "light.x" and c["condition"] == "unavailable" for c in offline)

    entry = await make_entry([rule([], title="Batteries")])
    hass.config_entries.async_update_subentry(
        entry, entry.subentries["rule1"], data={**entry.subentries["rule1"].data, "group": cfg}
    )
    await hass.async_block_till_done()
    assert await async_setup_component(hass, "websocket_api", {})
    websocket_api.async_register_command(hass, ws_group_member)
    websocket_api.async_register_command(hass, ws_rule)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id(
        {
            "type": "home_alerts/group_member",
            "rule_id": "rule1",
            "entity_id": ids[0],
            "include": False,
        }
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    group = entry.subentries["rule1"].data["group"]
    assert group["exclude_entities"] == [ids[0]] and group["include_entities"] == []

    await client.send_json_auto_id({"type": "home_alerts/rule", "rule_id": "rule1"})
    info = (await client.receive_json())["result"]
    assert [c["entity_id"] for c in info["checks"]] == [ids[1]]
    assert [c["entity_id"] for c in info["excluded"]] == [ids[0]]

    await client.send_json_auto_id(
        {
            "type": "home_alerts/group_member",
            "rule_id": "rule1",
            "entity_id": ids[0],
            "include": True,
        }
    )
    await client.receive_json()
    await hass.async_block_till_done()
    group = entry.subentries["rule1"].data["group"]
    assert group["exclude_entities"] == [] and group["include_entities"] == [ids[0]]

    await client.send_json_auto_id(
        {"type": "home_alerts/group_member", "rule_id": "nope", "entity_id": "x", "include": True}
    )
    assert (await client.receive_json())["error"]["code"] == "not_found"
