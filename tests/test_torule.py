"""Turning notification automations into Home Alerts rules."""

from __future__ import annotations

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.home_alerts.linked import apply_sends, find_sends
from custom_components.home_alerts.panel import (
    ws_automations,
    ws_convert,
    ws_edit_sends,
    ws_overview,
    ws_undo,
)
from custom_components.home_alerts.torule import analyse

from .conftest import PC, PHONE

PARTNER = "mobile_app_partner"

CRYING = {
    "id": "600",
    "alias": "Baby crying",
    "mode": "restart",
    "triggers": [
        {
            "trigger": "state",
            "entity_id": "binary_sensor.nursery_crying",
            "from": "off",
            "to": "on",
            "for": {"seconds": 2},
        }
    ],
    "actions": [
        {
            "parallel": [
                {"action": "tts.speak", "data": {"message": "Baby is crying"}},
                {
                    "action": "home_alerts.send",
                    "data": {
                        "title": "Baby crying",
                        "message": "The baby is crying",
                        "priority": "urgent",
                        "destinations": ["smart"],
                    },
                },
                {"action": f"notify.{PARTNER}", "data": {"message": "The baby is crying"}},
            ]
        }
    ],
}


def test_keeps_other_steps_and_stays_on() -> None:
    plan = analyse(CRYING, [PHONE], PC)
    assert plan["ready"] and plan["keeps_running"]
    rule = plan["rule"]
    assert rule["title"] == "Baby crying" and rule["priority"] == "urgent"
    (check,) = rule["checks"]
    assert check["entity_id"] == "binary_sensor.nursery_crying"
    assert check["condition"] == "state" and check["value"] == "on"
    assert check["for_minutes"] == 0 and check["message"] == "The baby is crying"
    assert any("whole minutes" in n for n in plan["notes"])
    kept = plan["automation"]["actions"][0]["parallel"]
    assert [s["action"] for s in kept] == ["tts.speak", f"notify.{PARTNER}"]


def test_only_notifications_switches_off() -> None:
    raw = {
        "id": "1",
        "alias": "Temp high",
        "triggers": [
            {"trigger": "numeric_state", "entity_id": "sensor.t", "above": 30, "for": "00:10:00"}
        ],
        "actions": [
            {"variables": {"x": 1}},
            {"action": f"notify.{PHONE}", "data": {"message": "Hot", "title": "Heat"}},
            {"action": "persistent_notification.create", "data": {"message": "Hot"}},
        ],
    }
    plan = analyse(raw, [PHONE], PC)
    assert plan["ready"] and not plan["keeps_running"]
    assert plan["rule"]["destinations"] == ["smart", "in_app"]
    (check,) = plan["rule"]["checks"]
    assert (check["condition"], check["value"], check["for_minutes"]) == ("above", 30, 10)


def test_event_entity_trigger() -> None:
    raw = {
        "id": "2",
        "alias": "Doorbell",
        "triggers": [{"trigger": "state", "entity_id": "event.doorbell"}],
        "actions": [{"action": f"notify.{PC}", "data": {"message": "Ding"}}],
    }
    plan = analyse(raw, [PHONE], PC)
    assert plan["ready"] and plan["rule"]["checks"][0]["condition"] == "event"


def test_reasons() -> None:
    def reason(**change) -> str:
        return analyse({**CRYING, **change}, [PHONE], PC)["reason"]

    assert reason(conditions=[{"condition": "state", "entity_id": "x", "state": "on"}]) == (
        "it has conditions"
    )
    assert reason(triggers=[{"trigger": "time", "at": "08:00"}]) == "a time trigger has no entity"
    assert reason(triggers=[{"trigger": "state", "entity_id": "sensor.x"}]) == (
        "a state trigger has no single 'to' state"
    )
    assert reason(
        actions=[{"action": "home_alerts.send", "data": {"message": "{{ trigger.id }}"}}]
    ) == ("its message is a template")
    assert reason(
        actions=[
            {"action": "home_alerts.send", "data": {"message": "a"}},
            {"action": "home_alerts.send", "data": {"message": "b"}},
        ]
    ) == ("it sends different messages")
    assert reason(actions=[{"action": "light.turn_on"}]) == (
        "it sends no notification to your phones or PC"
    )


def test_apply_sends() -> None:
    sends = find_sends(CRYING["actions"])
    assert len(sends) == 1
    new = apply_sends(CRYING, [{"message": "Crying!", "priority": "critical"}])
    step = new["actions"][0]["parallel"][1]["data"]
    assert step["message"] == "Crying!" and step["priority"] == "critical"
    assert step["title"] == "Baby crying"
    assert CRYING["actions"][0]["parallel"][1]["data"]["message"] == "The baby is crying"


async def test_convert_to_rule_and_undo(hass: HomeAssistant, make_entry, hass_ws_client) -> None:
    hass.states.async_set("binary_sensor.nursery_crying", "off", {"device_class": "sound"})
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                CRYING,
                {
                    "id": "601",
                    "alias": "Conditional",
                    "triggers": [{"trigger": "state", "entity_id": "binary_sensor.a", "to": "on"}],
                    "conditions": [
                        {"condition": "state", "entity_id": "binary_sensor.b", "state": "on"}
                    ],
                    "actions": [{"action": f"notify.{PHONE}", "data": {"message": "a"}}],
                },
            ]
        },
    )
    entry = await make_entry([])
    assert await async_setup_component(hass, "websocket_api", {})
    for command in (ws_automations, ws_convert, ws_undo, ws_overview, ws_edit_sends):
        websocket_api.async_register_command(hass, command)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "home_alerts/overview"})
    linked = (await client.receive_json())["result"]["automations"]
    assert linked[0]["title"] == "Baby crying" and linked[0]["rule_ready"]

    await client.send_json_auto_id({"type": "home_alerts/automations"})
    found = {a["name"]: a for a in (await client.receive_json())["result"]["automations"]}
    assert not found["Conditional"]["rule_ready"]
    assert found["Conditional"]["rule_reason"] == "it has conditions"

    await client.send_json_auto_id(
        {"type": "home_alerts/convert", "entity_id": "automation.conditional", "mode": "rule"}
    )
    error = (await client.receive_json())["error"]
    assert error["code"] == "not_convertible" and "conditions" in error["message"]

    await client.send_json_auto_id(
        {"type": "home_alerts/edit_sends", "entity_id": "automation.baby_crying",
         "sends": [{"message": "New", "priority": "bogus"}]}
    )  # fmt: skip
    edited = (await client.receive_json())["result"]
    data = edited["config"]["actions"][0]["parallel"][1]["data"]
    assert data["message"] == "New" and data["priority"] == "urgent"

    await client.send_json_auto_id(
        {"type": "home_alerts/convert", "entity_id": "automation.baby_crying", "mode": "rule"}
    )
    result = (await client.receive_json())["result"]
    assert result["id"] == "600" and not result["turn_off"]
    sub = entry.subentries[result["rule_id"]]
    assert sub.unique_id == "from_automation.baby_crying"
    assert sub.data["checks"][0]["entity_id"] == "binary_sensor.nursery_crying"
    assert "automation.baby_crying" in entry.runtime_data.prefs["rule_converted"]

    await client.send_json_auto_id({"type": "home_alerts/overview"})
    rules = (await client.receive_json())["result"]["rules"]
    assert any(r.get("from_automation") == "automation.baby_crying" for r in rules)

    await client.send_json_auto_id({"type": "home_alerts/automations"})
    found = {a["name"]: a for a in (await client.receive_json())["result"]["automations"]}
    assert found["Baby crying"]["to_rule"] and found["Baby crying"]["converted"]

    await client.send_json_auto_id(
        {"type": "home_alerts/undo", "entity_id": "automation.baby_crying"}
    )
    undone = (await client.receive_json())["result"]
    assert undone["config"] == CRYING and undone["turn_on"]
    await hass.async_block_till_done()
    assert result["rule_id"] not in entry.subentries
    assert entry.runtime_data.prefs["rule_converted"] == {}
