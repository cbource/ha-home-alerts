"""Suggestions for a device."""

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.home_alerts.suggest import async_suggest


def _device(hass: HomeAssistant) -> str:
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "leak1")}, name="Kitchen leak sensor"
    )
    reg = er.async_get(hass)
    reg.async_get_or_create(
        "binary_sensor",
        "test",
        "moist",
        device_id=device.id,
        original_device_class="moisture",
        original_name="Water",
    )
    reg.async_get_or_create(
        "sensor",
        "test",
        "batt",
        device_id=device.id,
        original_device_class="battery",
        entity_category=EntityCategory.DIAGNOSTIC,
        original_name="Battery",
    )
    reg.async_get_or_create(
        "sensor",
        "test",
        "rssi",
        device_id=device.id,
        original_device_class="signal_strength",
        entity_category=EntityCategory.DIAGNOSTIC,
        original_name="Signal",
    )
    reg.async_get_or_create(
        "number",
        "test",
        "sens",
        device_id=device.id,
        entity_category=EntityCategory.CONFIG,
        original_name="Sensitivity",
    )
    return device.id


async def test_device_suggestions(hass: HomeAssistant) -> None:
    device_id = _device(hass)
    result = async_suggest(hass, device_id)
    kinds = [s.template.kind for s in result]
    # Critical leak first, diagnostic battery kept, offline added, signal/config hidden.
    assert kinds[0] == "leak"
    assert "battery_below" in kinds
    assert "offline" in kinds
    assert len(result) == 3
    leak = result[0]
    assert leak.priority == "critical"
    assert leak.check["condition"] == "state" and leak.check["value"] == "on"
    assert "critical" in leak.label


async def test_unknown_device_has_no_templates(hass: HomeAssistant) -> None:
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "x")}, name="Button"
    )
    er.async_get(hass).async_get_or_create("button", "test", "b", device_id=device.id)
    assert async_suggest(hass, device.id) == []
