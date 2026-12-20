"""Setup screens and the rule wizard."""

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.home_alerts.const import DOMAIN, SUBENTRY_RULE

from .conftest import PC, PC_LOCK, PHONE


async def test_setup_flow_guesses_pc_entity(hass: HomeAssistant, phone_calls, pc_calls) -> None:
    hass.states.async_set(PC_LOCK, "on")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"phone_targets": [PHONE], "pc_target": PC}
    )
    assert result["step_id"] == "pc"
    suggested = {
        str(k): k.description.get("suggested_value")
        for k in result["data_schema"].schema
        if k.description
    }
    assert suggested["pc_active_entity"] == PC_LOCK
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pc_active_entity": PC_LOCK, "pc_active_state": "on"}
    )
    assert result["step_id"] == "quiet"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"quiet_start": "23:00:00", "quiet_end": "07:00:00", "quiet_min_priority": "urgent"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["pc_target"] == PC
    assert result["data"]["quiet_end"] == "07:00:00"


async def test_setup_without_pc(hass: HomeAssistant, phone_calls) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"phone_targets": [PHONE]}
    )
    assert result["step_id"] == "quiet"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"quiet_min_priority": "urgent"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "pc_target" not in result["data"]


async def test_options_flow(hass: HomeAssistant, make_entry, phone_calls, pc_calls) -> None:
    entry = await make_entry([])
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "user"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"phone_targets": [PHONE]}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"quiet_min_priority": "critical"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["quiet_min_priority"] == "critical"
    assert "pc_target" not in entry.options


async def _start_rule(hass: HomeAssistant, entry: MockConfigEntry):
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_RULE), context={"source": config_entries.SOURCE_USER}
    )


async def test_rule_from_device(hass: HomeAssistant, make_entry, phone_calls, pc_calls) -> None:
    entry = await make_entry([])
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "d")}, name="Back door"
    )
    er.async_get(hass).async_get_or_create(
        "binary_sensor", "test", "door", device_id=device.id, original_device_class="door"
    )
    result = await _start_rule(hass, entry)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"next_step_id": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )
    assert result["step_id"] == "pick"
    keys = [o["value"] for o in result["data_schema"].schema["suggestions"].config["options"]]
    left_open = next(k for k in keys if k.endswith("left_open"))
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"suggestions": [left_open]}
    )
    assert result["step_id"] == "delivery"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "title": "Back door",
            "priority": "normal",
            "destinations": ["smart"],
            "cooldown_minutes": 30,
            "clear_when_resolved": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    sub = next(iter(entry.subentries.values()))
    assert sub.title == "Back door"
    assert sub.data["checks"][0]["for_minutes"] == 10
    # Entry reloaded with the new rule: its switch exists.
    assert hass.states.async_all("switch")


async def test_rule_device_without_suggestions(hass, make_entry, phone_calls, pc_calls) -> None:
    entry = await make_entry([])
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "b")}, name="Button"
    )
    result = await _start_rule(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"next_step_id": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )
    assert result["errors"] == {"base": "no_suggestions"}


async def test_rule_custom_entity_and_reconfigure(hass, make_entry, phone_calls, pc_calls):
    entry = await make_entry([])
    hass.states.async_set("sensor.freezer", "-18", {"friendly_name": "Freezer"})
    result = await _start_rule(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"next_step_id": "entity"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"entity_id": "sensor.freezer", "condition": "above", "value": "warm", "for_minutes": 15},
    )
    assert result["errors"] == {"value": "value_number"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"entity_id": "sensor.freezer", "condition": "above", "value": "-10", "for_minutes": 15},
    )
    assert result["step_id"] == "delivery"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "title": "Freezer",
            "priority": "urgent",
            "destinations": ["smart", "in_app"],
            "cooldown_minutes": 60,
            "clear_when_resolved": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    sub = next(iter(entry.subentries.values()))
    assert sub.data["checks"][0]["message"] == "{name} above -10 for 15 min"

    result = await entry.start_subentry_reconfigure_flow(hass, sub.subentry_id)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "title": "Freezer warm",
            "priority": "critical",
            "destinations": ["phone"],
            "cooldown_minutes": 5,
            "clear_when_resolved": False,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    sub = entry.subentries[sub.subentry_id]
    assert sub.title == "Freezer warm" and sub.data["priority"] == "critical"
    assert sub.data["checks"]


async def test_single_instance(hass: HomeAssistant, make_entry, phone_calls, pc_calls) -> None:
    await make_entry([])
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
