"""Rules firing, routing, cooldown, quiet hours, clearing and the send action."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.home_alerts.const import DOMAIN
from custom_components.home_alerts.engine import in_quiet_hours

from .conftest import PC_LOCK, check, rule

LEAK = "binary_sensor.kitchen_leak"


async def test_fires_to_phone_when_pc_locked(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(PC_LOCK, "off")
    hass.states.async_set(LEAK, "off", {"friendly_name": "Kitchen leak"})
    await make_entry([rule([check(LEAK)], priority="normal")])
    hass.states.async_set(LEAK, "on", {"friendly_name": "Kitchen leak"})
    await hass.async_block_till_done()
    assert len(phone_calls) == 1 and not pc_calls
    data = phone_calls[0].data
    assert data["message"] == "Kitchen leak: water"
    assert data["title"] == "Kitchen leak"
    assert data["data"]["push"]["interruption-level"] == "active"


async def test_smart_goes_to_pc_when_unlocked(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(PC_LOCK, "on")
    hass.states.async_set(LEAK, "off")
    await make_entry([rule([check(LEAK)], priority="normal")])
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    assert len(pc_calls) == 1 and not phone_calls
    assert "data" not in pc_calls[0].data


async def test_critical_reaches_phone_even_at_pc(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(PC_LOCK, "on")
    hass.states.async_set(LEAK, "off")
    await make_entry([rule([check(LEAK)], priority="critical")])
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    assert len(pc_calls) == 1 and len(phone_calls) == 1
    push = phone_calls[0].data["data"]["push"]
    assert push["interruption-level"] == "critical" and push["sound"]["critical"] == 1


async def test_for_minutes_and_clear(hass, make_entry, phone_calls, pc_calls) -> None:
    door = "binary_sensor.back_door"
    hass.states.async_set(door, "off")
    await make_entry([rule([check(door, minutes=10, message="{name} open")], priority="normal")])
    hass.states.async_set(door, "on")
    await hass.async_block_till_done()
    assert not phone_calls
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=11))
    await hass.async_block_till_done()
    assert len(phone_calls) == 1
    tag = phone_calls[0].data["data"]["tag"]
    hass.states.async_set(door, "off")
    await hass.async_block_till_done()
    assert phone_calls[1].data == {"message": "clear_notification", "data": {"tag": tag}}


async def test_short_blip_does_not_fire(hass, make_entry, phone_calls, pc_calls) -> None:
    door = "binary_sensor.back_door"
    hass.states.async_set(door, "off")
    await make_entry([rule([check(door, minutes=10)], priority="normal")])
    hass.states.async_set(door, "on")
    await hass.async_block_till_done()
    hass.states.async_set(door, "off")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=11))
    await hass.async_block_till_done()
    assert not phone_calls


async def test_cooldown(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(LEAK, "off")
    entry = await make_entry([rule([check(LEAK)], priority="normal", cooldown=30)])
    for _ in range(2):
        hass.states.async_set(LEAK, "on")
        await hass.async_block_till_done()
        hass.states.async_set(LEAK, "off")
        await hass.async_block_till_done()
    sends = [c for c in phone_calls if c.data["message"] != "clear_notification"]
    assert len(sends) == 1
    assert entry.runtime_data.history[0]["outcome"] in ("cooldown",)


async def test_already_true_at_startup_is_not_resent(hass, make_entry, phone_calls, pc_calls):
    hass.states.async_set(LEAK, "on")
    await make_entry([rule([check(LEAK)])])
    await hass.async_block_till_done()
    assert not phone_calls


async def test_quiet_hours_hold_then_flush(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(LEAK, "off")
    with patch("custom_components.home_alerts.engine.AlertEngine._quiet_now", return_value=True):
        entry = await make_entry(
            [rule([check(LEAK)], priority="normal")], quiet_start="23:00:00", quiet_end="07:00:00"
        )
        hass.states.async_set(LEAK, "on")
        await hass.async_block_till_done()
        assert not phone_calls
        assert entry.runtime_data.held
    await entry.runtime_data._flush_held()
    assert len(phone_calls) == 1
    assert not entry.runtime_data.held


async def test_quiet_hours_let_critical_through(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(LEAK, "off")
    with patch("custom_components.home_alerts.engine.AlertEngine._quiet_now", return_value=True):
        await make_entry(
            [rule([check(LEAK)], priority="critical")], quiet_start="23:00:00", quiet_end="07:00:00"
        )
        hass.states.async_set(LEAK, "on")
        await hass.async_block_till_done()
    assert len(phone_calls) == 1


def test_quiet_window() -> None:
    from datetime import time

    assert in_quiet_hours(time(23, 30), time(23), time(7))
    assert in_quiet_hours(time(6, 59), time(23), time(7))
    assert not in_quiet_hours(time(12), time(23), time(7))
    assert in_quiet_hours(time(13), time(12), time(14))
    assert not in_quiet_hours(time(13), None, time(14))


async def test_disabled_rule_switch(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(LEAK, "off")
    await make_entry([rule([check(LEAK)])])
    switch = next(s.entity_id for s in hass.states.async_all("switch"))
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    assert not phone_calls


async def test_event_doorbell(hass, make_entry, phone_calls, pc_calls) -> None:
    bell = "event.doorbell"
    hass.states.async_set(bell, "2026-12-20T10:00:00")
    await make_entry(
        [
            rule(
                [check(bell, condition="event", value=None, message="Someone is at the door")],
                priority="urgent",
                cooldown=0,
            )
        ]
    )
    hass.states.async_set(bell, "2026-12-20T10:05:00")
    await hass.async_block_till_done()
    hass.states.async_set(bell, "2026-12-20T10:06:00")
    await hass.async_block_till_done()
    assert len(phone_calls) == 2
    assert phone_calls[0].data["data"]["push"]["interruption-level"] == "time-sensitive"


async def test_in_app_and_dismiss(hass, make_entry, setup_component, phone_calls, pc_calls):
    hass.states.async_set(LEAK, "off")
    await make_entry([rule([check(LEAK)], destinations=["in_app"])])
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    from homeassistant.components import persistent_notification as pn

    notes = pn._async_get_or_create_notifications(hass)
    assert any(k.startswith("home_alerts_") for k in notes)
    hass.states.async_set(LEAK, "off")
    await hass.async_block_till_done()
    assert not any(k.startswith("home_alerts_") for k in notes)


async def test_send_action_and_sensor(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(PC_LOCK, "on")
    await make_entry([])
    result = await hass.services.async_call(
        DOMAIN,
        "send",
        {"message": "Dishwasher done", "priority": "info"},
        blocking=True,
        return_response=True,
    )
    assert result == {"outcome": "sent", "targets": ["pc:mobile_app_desktop"]}
    sensor = next(s for s in hass.states.async_all("sensor"))
    assert sensor.state == "sent: Dishwasher done"
    assert sensor.attributes["pc_in_use"] is True


async def test_missing_service_is_skipped(hass: HomeAssistant, make_entry) -> None:
    hass.states.async_set(LEAK, "off")
    entry = await make_entry([rule([check(LEAK)])])
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    assert entry.runtime_data.history[0]["outcome"] == "no_target"


async def test_smart_falls_back_to_phone_when_pc_fails(hass, make_entry, phone_calls) -> None:
    """PC unlocked but its notify call fails (agent not connected): phone gets it."""
    from homeassistant.exceptions import HomeAssistantError

    async def _fail(call):
        raise HomeAssistantError("not connected to local push notifications")

    hass.services.async_register("notify", "mobile_app_desktop", _fail)
    hass.states.async_set(PC_LOCK, "on")
    hass.states.async_set(LEAK, "off")
    entry = await make_entry([rule([check(LEAK)], priority="normal")])
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    assert len(phone_calls) == 1
    last = entry.runtime_data.history[0]
    assert last["outcome"] == "sent_fallback"
    assert last["targets"] == ["phone:mobile_app_phone"]


async def _battery_device(hass, name: str, labels: set[str] | None = None) -> str:
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", name)}, name=name
    )
    if labels:
        dr.async_get(hass).async_update_device(device.id, labels=labels)
    ent = er.async_get(hass).async_get_or_create(
        "sensor",
        "test",
        f"{name}_bat",
        device_id=device.id,
        original_device_class="battery",
        suggested_object_id=f"{name}_battery",
    )
    return ent.entity_id


def _group_rule(kind="battery_low", minutes=0, **extra):
    from homeassistant.config_entries import ConfigSubentryData

    return ConfigSubentryData(
        data={
            "title": "Batteries",
            "priority": "info",
            "destinations": ["phone"],
            "cooldown_minutes": 0,
            "clear_when_resolved": True,
            "checks": [],
            "group": {
                "kind": kind,
                "threshold": 20,
                "for_minutes": minutes,
                "exclude_labels": ["intentionally_offline"],
                **extra,
            },
        },
        subentry_id="grp",
        subentry_type="rule",
        title="Batteries",
        unique_id=None,
    )


async def test_group_battery_rule(hass, make_entry, phone_calls, pc_calls) -> None:
    from homeassistant.helpers import label_registry as lr

    lr.async_get(hass).async_create("intentionally_offline")
    a = await _battery_device(hass, "remote")
    b = await _battery_device(hass, "spare", labels={"intentionally_offline"})
    hass.states.async_set(a, "80", {"unit_of_measurement": "%"})
    hass.states.async_set(b, "80", {"unit_of_measurement": "%"})
    entry = await make_entry([_group_rule()])
    assert entry.runtime_data.sizes["grp"] == 1
    hass.states.async_set(b, "5", {"unit_of_measurement": "%"})
    hass.states.async_set(a, "12", {"unit_of_measurement": "%", "friendly_name": "Remote"})
    await hass.async_block_till_done()
    assert len(phone_calls) == 1
    assert phone_calls[0].data["message"] == "Remote: battery at 12%"
    assert phone_calls[0].data["data"]["push"]["interruption-level"] == "passive"
    assert phone_calls[0].data["data"]["tag"] == f"grp_{a}"


async def test_group_offline_rule(hass, make_entry, phone_calls, pc_calls) -> None:
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "plug")}, name="Desk plug"
    )
    reg = er.async_get(hass)
    reg.async_get_or_create("button", "test", "id", device_id=device.id)
    sw = reg.async_get_or_create("switch", "test", "sw", device_id=device.id).entity_id
    hass.states.async_set(sw, "on")
    entry = await make_entry([_group_rule(kind="offline", minutes=30)])
    assert entry.runtime_data.sizes["grp"] == 1
    hass.states.async_set(sw, "unavailable")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=31))
    await hass.async_block_till_done()
    assert phone_calls[0].data["message"] == "Desk plug has been offline for 30 minutes"


async def test_group_reloads_when_entities_are_added(hass, make_entry, phone_calls, pc_calls):
    a = await _battery_device(hass, "remote")
    entry = await make_entry([_group_rule()])
    assert entry.runtime_data.sizes["grp"] == 1
    await _battery_device(hass, "new")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert entry.runtime_data.sizes["grp"] == 2
    assert a


async def test_already_offline_at_startup_is_not_reported(hass, make_entry, phone_calls, pc_calls):
    plug = "switch.printer"
    hass.states.async_set(plug, "unavailable")
    await make_entry([rule([check(plug, condition="unavailable", value=None, minutes=30)])])
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=31))
    await hass.async_block_till_done()
    assert not phone_calls
    # Comes back, then fails again: now it is reported.
    hass.states.async_set(plug, "on")
    await hass.async_block_till_done()
    hass.states.async_set(plug, "unavailable")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=62))
    await hass.async_block_till_done()
    assert len(phone_calls) == 1


async def test_daily_summary_collects_info(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(LEAK, "off", {"friendly_name": "Leak"})
    entry = await make_entry([rule([check(LEAK)], priority="info")], digest_time="18:00:00")
    hass.states.async_set(LEAK, "on", {"friendly_name": "Leak"})
    await hass.async_block_till_done()
    assert not phone_calls
    engine = entry.runtime_data
    assert len(engine.digest) == 1 and engine.history[0]["outcome"] == "digest"
    assert await engine.async_send_digest() == "sent"
    assert phone_calls[0].data["title"] == "Daily summary (1)"
    assert "Leak: water" in phone_calls[0].data["message"]
    assert await engine.async_send_digest() == "empty"


async def test_summary_drops_resolved_items(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(LEAK, "off")
    entry = await make_entry([rule([check(LEAK)], priority="info")], digest_time="18:00:00")
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    hass.states.async_set(LEAK, "off")
    await hass.async_block_till_done()
    assert entry.runtime_data.digest == []


async def test_critical_repeats_until_acknowledged(hass, make_entry, phone_calls, pc_calls):
    hass.states.async_set(PC_LOCK, "off")
    hass.states.async_set(LEAK, "off")
    entry = await make_entry([rule([check(LEAK)], priority="critical")], repeat_critical_minutes=5)
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    first = phone_calls[0].data["data"]
    assert first["actions"][0]["action"] == f"HOME_ALERTS_ACK_{first['tag']}"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=6))
    await hass.async_block_till_done()
    assert len(phone_calls) == 2
    assert entry.runtime_data.history[0]["outcome"] == "repeat 1"
    # Tap "Got it" on the phone.
    hass.bus.async_fire("mobile_app_notification_action", {"action": first["actions"][0]["action"]})
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=20))
    await hass.async_block_till_done()
    assert len(phone_calls) == 2
    assert entry.runtime_data.active_alerts()[0]["acked"] is True


async def test_critical_repeat_stops_when_resolved_and_ack_service(
    hass, make_entry, phone_calls, pc_calls
):
    hass.states.async_set(PC_LOCK, "off")
    hass.states.async_set(LEAK, "off")
    await make_entry([rule([check(LEAK)], priority="critical")])
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    result = await hass.services.async_call(
        DOMAIN, "acknowledge", {}, blocking=True, return_response=True
    )
    assert result == {"acknowledged": 1}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=6))
    await hass.async_block_till_done()
    assert len([c for c in phone_calls if c.data["message"] != "clear_notification"]) == 1


async def test_repeat_off(hass, make_entry, phone_calls, pc_calls) -> None:
    hass.states.async_set(PC_LOCK, "off")
    hass.states.async_set(LEAK, "off")
    await make_entry([rule([check(LEAK)], priority="critical")], repeat_critical_minutes=0)
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=30))
    await hass.async_block_till_done()
    assert len(phone_calls) == 1


async def test_repairs_forwarded_and_cleared(hass, make_entry, phone_calls, pc_calls) -> None:
    from homeassistant.helpers import issue_registry as ir

    hass.states.async_set(PC_LOCK, "off")
    await make_entry([], forward_repairs=True)
    ir.async_create_issue(
        hass,
        "test",
        "broken",
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key="broken",
    )
    await hass.async_block_till_done()
    assert phone_calls[0].data["title"] == "Home Assistant repair"
    assert phone_calls[0].data["message"] == "test: broken"
    ir.async_delete_issue(hass, "test", "broken")
    await hass.async_block_till_done()
    assert phone_calls[1].data["message"] == "clear_notification"


async def test_repairs_off_by_default(hass, make_entry, phone_calls, pc_calls) -> None:
    from homeassistant.helpers import issue_registry as ir

    await make_entry([])
    ir.async_create_issue(
        hass, "test", "x", is_fixable=False, severity=ir.IssueSeverity.ERROR, translation_key="x"
    )
    await hass.async_block_till_done()
    assert not phone_calls


async def test_overview_websocket(hass, make_entry, phone_calls, pc_calls, hass_ws_client):
    from homeassistant.components import websocket_api
    from homeassistant.setup import async_setup_component

    from custom_components.home_alerts.panel import ws_overview

    assert await async_setup_component(hass, "websocket_api", {})
    websocket_api.async_register_command(hass, ws_overview)
    hass.states.async_set(LEAK, "off")
    await make_entry([rule([check(LEAK)], priority="normal")])
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "home_alerts/overview"})
    msg = await client.receive_json()
    assert msg["success"]
    result = msg["result"]
    assert result["loaded"] and result["rules"][0]["watched"] == 1
    assert result["rules"][0]["switch"].startswith("switch.")
    assert result["active"][0]["entity_id"] == LEAK
    assert result["history"][0]["outcome"] == "sent"


async def test_sensor_shows_watched_count_at_start(hass, make_entry, phone_calls, pc_calls):
    hass.states.async_set(LEAK, "off")
    await make_entry([rule([check(LEAK), check("binary_sensor.other")])])
    sensor = next(s for s in hass.states.async_all("sensor"))
    assert sensor.attributes["watched"] == 2
