"""Converting notification automations to Home Alerts."""

from __future__ import annotations

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.home_alerts.convert import convert
from custom_components.home_alerts.panel import ws_automations, ws_convert, ws_undo

from .conftest import PC, PHONE

PARTNER = "mobile_app_partner"


def _push(level: str, **extra) -> dict:
    return {"push": {"interruption-level": level}, **extra}


DOOR = {
    "id": "100",
    "alias": "Door left open",
    "triggers": [{"trigger": "state", "entity_id": "binary_sensor.door", "to": "on"}],
    "actions": [
        {"variables": {"title": "Door", "msg": "Open"}},
        {
            "choose": [
                {
                    "conditions": [{"condition": "trigger", "id": "x"}],
                    "sequence": [{"action": "lock.lock", "target": {"entity_id": "lock.front"}}],
                }
            ]
        },
        {
            "parallel": [
                {
                    "action": f"notify.{PHONE}",
                    "data": {
                        "title": "{{ title }}",
                        "message": "{{ msg }}",
                        "data": _push(
                            "time-sensitive",
                            tag="front-door",
                            actions=[{"action": "LOCK", "title": "Lock now"}],
                        ),
                    },
                },
                {
                    "action": f"notify.{PARTNER}",
                    "data": {"title": "{{ title }}", "message": "{{ msg }}"},
                },
            ]
        },
    ],
    "mode": "queued",
}


def test_convert_keeps_everything_else() -> None:
    result = convert(DOOR, [PHONE], PC)
    assert result.replaced == 1 and result.sends == 1
    assert result.priority == "urgent"
    assert result.kept == [f"notify.{PARTNER}"]
    actions = result.config["actions"]
    assert actions[0] == DOOR["actions"][0] and actions[1] == DOOR["actions"][1]
    send, partner = actions[2]["parallel"]
    assert send == {
        "action": "home_alerts.send",
        "data": {
            "title": "{{ title }}",
            "message": "{{ msg }}",
            "priority": "urgent",
            "destinations": ["smart"],
            "tag": "front-door",
            "data": {"actions": [{"action": "LOCK", "title": "Lock now"}]},
        },
    }
    assert partner == DOOR["actions"][2]["parallel"][1]
    # The original is untouched.
    assert DOOR["actions"][2]["parallel"][0]["action"] == f"notify.{PHONE}"


def test_duplicates_merge_and_priority_override() -> None:
    config = {
        "alias": "Crying",
        "action": [
            {"service": f"notify.{PHONE}", "data": {"message": "Crying"}},
            {
                "service": f"notify.{PC}",
                "data": {"message": "Crying", "data": _push("passive")},
                "continue_on_error": True,
            },
            {"service": "persistent_notification.create", "data": {"message": "Crying"}},
            {"service": f"notify.{PHONE}", "enabled": False, "data": {"message": "Off"}},
        ],
    }
    result = convert(config, [PHONE], PC, priority="critical")
    assert result.replaced == 3 and result.sends == 1
    send = result.config["action"][0]
    assert send["data"]["title"] == "Crying"
    assert send["data"]["destinations"] == ["smart", "in_app"]
    assert send["data"]["priority"] == "critical"
    assert result.config["action"][1]["enabled"] is False


def test_critical_sound_and_nested_blocks() -> None:
    config = {
        "alias": "Alarm",
        "actions": [
            {
                "if": [],
                "then": [
                    {
                        "repeat": {
                            "count": 2,
                            "sequence": [
                                {
                                    "action": f"notify.{PHONE}",
                                    "data": {
                                        "message": "Alarm",
                                        "data": {"push": {"sound": {"critical": 1}}},
                                    },
                                }
                            ],
                        }
                    }
                ],
                "else": {"action": "home_alerts.send", "data": {"message": "x"}},
            }
        ],
    }
    result = convert(config, [PHONE], None)
    assert result.priority == "critical" and result.uses_home_alerts
    seq = result.config["actions"][0]["then"][0]["repeat"]["sequence"]
    assert seq[0]["action"] == "home_alerts.send"


def test_nothing_to_convert() -> None:
    config = {"alias": "TV", "actions": [{"action": f"notify.{PARTNER}", "data": {"message": "x"}}]}
    result = convert(config, [PHONE], PC)
    assert result.replaced == 0 and result.kept == [f"notify.{PARTNER}"]


async def test_send_passes_phone_extras(hass: HomeAssistant, make_entry, phone_calls) -> None:
    hass.states.async_set("binary_sensor.desktop_screen_lock", "off")
    await make_entry([])
    await hass.services.async_call(
        "home_alerts",
        "send",
        {
            "message": "Door",
            "priority": "critical",
            "tag": "front-door",
            "data": {"actions": [{"action": "LOCK", "title": "Lock now"}], "url": "/x"},
        },
        blocking=True,
    )
    payload = phone_calls[-1].data["data"]
    assert payload["tag"] == "front-door" and payload["url"] == "/x"
    assert payload["push"]["interruption-level"] == "critical"
    assert [a["action"] for a in payload["actions"]] == ["LOCK", "HOME_ALERTS_ACK_front-door"]


async def test_scan_convert_undo(hass: HomeAssistant, make_entry, hass_ws_client) -> None:
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {**DOOR, "triggers": [{"trigger": "event", "event_type": "x"}]},
                {
                    "alias": "No id",
                    "triggers": [{"trigger": "event", "event_type": "y"}],
                    "actions": [{"action": f"notify.{PHONE}", "data": {"message": "y"}}],
                },
                {
                    "id": "300",
                    "alias": "Unrelated",
                    "triggers": [{"trigger": "event", "event_type": "z"}],
                    "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.a"}}],
                },
            ]
        },
    )
    entry = await make_entry([])
    assert await async_setup_component(hass, "websocket_api", {})
    for command in (ws_automations, ws_convert, ws_undo):
        websocket_api.async_register_command(hass, command)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "home_alerts/automations"})
    found = (await client.receive_json())["result"]["automations"]
    assert {a["name"] for a in found} == {"Door left open", "No id"}
    door = next(a for a in found if a["name"] == "Door left open")
    assert door["editable"] and door["priority"] == "urgent" and door["kept"]
    assert not next(a for a in found if a["name"] == "No id")["editable"]

    await client.send_json_auto_id(
        {"type": "home_alerts/convert", "entity_id": door["entity_id"], "priority": "normal"}
    )
    msg = (await client.receive_json())["result"]
    assert msg["id"] == "100"
    send = msg["config"]["actions"][2]["parallel"][0]
    assert send["data"]["priority"] == "normal"
    assert door["entity_id"] in entry.runtime_data.prefs["converted"]

    await client.send_json_auto_id({"type": "home_alerts/undo", "entity_id": door["entity_id"]})
    msg = (await client.receive_json())["result"]
    assert msg["config"]["actions"][2]["parallel"][0]["action"] == f"notify.{PHONE}"

    # The automation was not actually saved, so the stale copy is forgotten on the next scan.
    await client.send_json_auto_id({"type": "home_alerts/automations"})
    found = (await client.receive_json())["result"]["automations"]
    assert not next(a for a in found if a["name"] == "Door left open")["converted"]
    assert entry.runtime_data.prefs["converted"] == {}

    await client.send_json_auto_id({"type": "home_alerts/undo", "entity_id": door["entity_id"]})
    assert (await client.receive_json())["error"]["code"] == "not_found"
    await client.send_json_auto_id({"type": "home_alerts/convert", "entity_id": "automation.x"})
    assert (await client.receive_json())["error"]["code"] == "not_convertible"


async def test_linked_automations_in_overview(
    hass: HomeAssistant, make_entry, hass_ws_client
) -> None:
    from homeassistant.helpers import entity_registry as er

    from custom_components.home_alerts.linked import describe_trigger
    from custom_components.home_alerts.panel import ws_automation_category, ws_overview

    er.async_get(hass).async_get_or_create(
        "binary_sensor",
        "test",
        "leak",
        suggested_object_id="leak",
        original_device_class="moisture",
    )
    hass.states.async_set("binary_sensor.leak", "off", {"friendly_name": "Leak"})
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "500",
                    "alias": "Leak alarm",
                    "triggers": [
                        {"trigger": "state", "entity_id": "binary_sensor.leak", "to": "on"}
                    ],
                    "actions": [
                        {"action": "light.turn_on"},
                        {
                            "parallel": [
                                {
                                    "action": "home_alerts.send",
                                    "data": {"message": "Water", "priority": "critical"},
                                },
                                {
                                    "action": "home_alerts.send",
                                    "enabled": False,
                                    "data": {"message": "Off"},
                                },
                            ]
                        },
                    ],
                },
                {
                    "id": "501",
                    "alias": "Plain",
                    "triggers": [{"trigger": "event", "event_type": "x"}],
                    "actions": [{"action": "light.turn_on"}],
                },
            ]
        },
    )
    await make_entry([])
    assert await async_setup_component(hass, "websocket_api", {})
    websocket_api.async_register_command(hass, ws_overview)
    websocket_api.async_register_command(hass, ws_automation_category)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "home_alerts/overview"})
    autos = (await client.receive_json())["result"]["automations"]
    assert [a["title"] for a in autos] == ["Leak alarm"]
    leak = autos[0]
    assert leak["category"] == "safety" and not leak["category_chosen"]
    assert leak["priority"] == "critical" and len(leak["sends"]) == 1
    assert leak["triggers"] == ["Leak changes to on"]

    await client.send_json_auto_id(
        {
            "type": "home_alerts/automation_category",
            "entity_id": leak["entity_id"],
            "category": "security",
        }
    )
    await client.receive_json()
    await client.send_json_auto_id({"type": "home_alerts/overview"})
    leak = (await client.receive_json())["result"]["automations"][0]
    assert leak["category"] == "security" and leak["category_chosen"]

    assert describe_trigger(hass, {"trigger": "time", "at": "23:00:00"}) == "At 23:00:00"
    assert (
        describe_trigger(
            hass,
            {
                "trigger": "numeric_state",
                "entity_id": "sensor.t",
                "above": 5,
                "for": {"minutes": 2},
            },
        )
        == "sensor.t goes above 5 for 2 minutes"
    )
    assert describe_trigger(hass, {"trigger": "sun"}) == "A sun trigger"
