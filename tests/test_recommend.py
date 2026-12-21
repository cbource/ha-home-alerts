"""Recommended alerts and the one-go install."""

from __future__ import annotations

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.home_alerts.panel import ws_install, ws_recommendations
from custom_components.home_alerts.recommend import async_install, async_recommendations

from .conftest import check, rule


def _home(hass: HomeAssistant) -> dict[str, str]:
    """A leak sensor with a battery and a door contact."""
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    devices = dr.async_get(hass)
    reg = er.async_get(hass)
    leak = devices.async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "leak")}, name="Kitchen leak"
    )
    door = devices.async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "door")}, name="Front door"
    )
    ids = {
        "water": reg.async_get_or_create(
            "binary_sensor",
            "test",
            "water",
            device_id=leak.id,
            original_device_class="moisture",
            original_name="Water",
        ).entity_id,
        "battery": reg.async_get_or_create(
            "sensor",
            "test",
            "batt",
            device_id=leak.id,
            original_device_class="battery",
            original_name="Battery",
        ).entity_id,
        "door": reg.async_get_or_create(
            "binary_sensor",
            "test",
            "door",
            device_id=door.id,
            original_device_class="door",
            original_name="Door",
        ).entity_id,
    }
    return ids


def _keys(recs: dict) -> list[str]:
    return [g["key"] for g in recs["groups"]] + [
        i["key"] for c in recs["categories"] for i in c["items"]
    ]


async def test_recommendations_by_category(hass: HomeAssistant, make_entry) -> None:
    ids = _home(hass)
    entry = await make_entry([])
    recs = async_recommendations(hass, entry)

    cats = {c["id"]: c for c in recs["categories"]}
    assert "safety" in cats
    water = next(i for i in cats["safety"]["items"] if i["entity_id"] == ids["water"])
    assert water["priority"] == "critical" and water["default"]
    # Batteries come as one whole-home rule, not one alert per device.
    assert not any(i["entity_id"] == ids["battery"] for c in recs["categories"] for i in c["items"])
    battery = next(g for g in recs["groups"] if g["key"] == "group:battery")
    assert battery["count"] == 1 and battery["default"]


async def test_install_then_nothing_left(hass: HomeAssistant, make_entry) -> None:
    _home(hass)
    entry = await make_entry([])
    keys = _keys(async_recommendations(hass, entry))

    result = async_install(hass, entry, keys)
    await hass.async_block_till_done()
    assert result["rules"] >= 2 and result["alerts"] >= 1
    titles = {s.title for s in entry.subentries.values()}
    assert "Safety: Water detected" in titles and "Any battery below 20 %" in titles

    recs = async_recommendations(hass, entry)
    assert _keys(recs) == [] or all(k == "group:offline" for k in _keys(recs))
    # Installing the same keys again changes nothing.
    assert async_install(hass, entry, keys) == {"rules": 0, "alerts": 0}


async def test_install_merges_into_existing_category(hass: HomeAssistant, make_entry) -> None:
    ids = _home(hass)
    entry = await make_entry([])
    leak_key = f"{ids['water']}|leak"
    async_install(hass, entry, [leak_key])
    await hass.async_block_till_done()
    safety = next(s for s in entry.subentries.values() if s.unique_id == "recommended_safety")
    assert len(safety.data["checks"]) == 1

    # A second safety device appears later and is merged into the same rule.
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    smoke_dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "smoke")}, name="Hall smoke"
    )
    smoke = (
        er.async_get(hass)
        .async_get_or_create(
            "binary_sensor",
            "test",
            "smoke",
            device_id=smoke_dev.id,
            original_device_class="smoke",
            original_name="Smoke",
        )
        .entity_id
    )
    result = async_install(hass, entry, [f"{smoke}|smoke"])
    await hass.async_block_till_done()
    assert result == {"rules": 0, "alerts": 1}
    safety = next(s for s in entry.subentries.values() if s.unique_id == "recommended_safety")
    assert {c["entity_id"] for c in safety.data["checks"]} == {ids["water"], smoke}


async def test_already_covered_is_not_recommended(hass: HomeAssistant, make_entry) -> None:
    ids = _home(hass)
    entry = await make_entry([rule([check(ids["water"])])])
    recs = async_recommendations(hass, entry)
    assert not any(i["entity_id"] == ids["water"] for c in recs["categories"] for i in c["items"])


async def test_websocket_commands(hass: HomeAssistant, make_entry, hass_ws_client) -> None:
    ids = _home(hass)
    assert await async_setup_component(hass, "websocket_api", {})
    websocket_api.async_register_command(hass, ws_recommendations)
    websocket_api.async_register_command(hass, ws_install)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "home_alerts/recommendations"})
    msg = await client.receive_json()
    assert msg["success"] is False and msg["error"]["code"] == "not_loaded"

    await make_entry([])
    await client.send_json_auto_id({"type": "home_alerts/recommendations"})
    msg = await client.receive_json()
    assert msg["success"]
    assert any(
        i["entity_id"] == ids["door"] for c in msg["result"]["categories"] for i in c["items"]
    )

    await client.send_json_auto_id(
        {"type": "home_alerts/install", "keys": [f"{ids['water']}|leak"]}
    )
    msg = await client.receive_json()
    assert msg["success"] and msg["result"] == {"rules": 1, "alerts": 1}


async def test_overview_shape(hass: HomeAssistant, make_entry, hass_ws_client) -> None:
    from custom_components.home_alerts.panel import ws_overview

    ids = _home(hass)
    assert await async_setup_component(hass, "websocket_api", {})
    websocket_api.async_register_command(hass, ws_overview)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "home_alerts/overview"})
    assert (await client.receive_json())["result"] == {"loaded": False}

    await make_entry([rule([check(ids["water"])])])
    await client.send_json_auto_id({"type": "home_alerts/overview"})
    result = (await client.receive_json())["result"]
    assert result["loaded"] and result["has_pc"]
    assert result["rules"][0]["watched"] == 1
    assert len(result["stats"]["days"]) == 14
    assert {"active", "history", "held", "digest", "quiet"} <= result.keys()


async def test_details_and_dismiss(hass: HomeAssistant, make_entry, hass_ws_client) -> None:
    from custom_components.home_alerts.panel import ws_dismiss

    ids = _home(hass)
    hass.states.async_set(ids["battery"], "54", {"unit_of_measurement": "%"})
    entry = await make_entry([])
    recs = async_recommendations(hass, entry)
    water = next(
        i for c in recs["categories"] for i in c["items"] if i["entity_id"] == ids["water"]
    )
    assert water["details"]["device"] == "Kitchen leak"
    assert water["details"]["integration"] == "test"
    assert water["when"] == "is on"
    battery = next(g for g in recs["groups"] if g["key"] == "group:battery")
    assert battery["entities"][0]["state"] == "54 %"

    assert await async_setup_component(hass, "websocket_api", {})
    websocket_api.async_register_command(hass, ws_dismiss)
    client = await hass_ws_client(hass)
    for key in (water["key"], "group:battery"):
        await client.send_json_auto_id({"type": "home_alerts/dismiss", "key": key})
        assert (await client.receive_json())["success"]
    recs = async_recommendations(hass, entry)
    assert water["key"] not in _keys(recs)
    assert {d["key"] for d in recs["dismissed"]} == {water["key"], "group:battery"}

    await client.send_json_auto_id(
        {"type": "home_alerts/dismiss", "key": water["key"], "dismissed": False}
    )
    await client.receive_json()
    assert water["key"] in _keys(async_recommendations(hass, entry))
