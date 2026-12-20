"""One switch per rule to turn it on or off."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import HomeAlertsConfigEntry
from .const import DOMAIN, SUBENTRY_RULE
from .engine import AlertEngine


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeAlertsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a switch for every rule."""
    engine = entry.runtime_data
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_RULE:
            continue
        async_add_entities(
            [RuleSwitch(engine, subentry.subentry_id, subentry.title)],
            config_subentry_id=subentry.subentry_id,
        )


class RuleSwitch(RestoreEntity, SwitchEntity):
    """Enable or mute one alert rule."""

    _attr_has_entity_name = True
    _attr_translation_key = "rule_enabled"
    _attr_icon = "mdi:bell-badge"

    def __init__(self, engine: AlertEngine, rule_id: str, title: str) -> None:
        self._engine = engine
        self._rule_id = rule_id
        self._attr_unique_id = f"{rule_id}_enabled"
        self._attr_is_on = True
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, rule_id)},
            name=title,
            entry_type=DeviceEntryType.SERVICE,
            manufacturer="Home Alerts",
            model="Alert rule",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_OFF:
            self._attr_is_on = False
        self._engine.set_enabled(self._rule_id, self._attr_is_on)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._set(False)

    def _set(self, value: bool) -> None:
        self._attr_is_on = value
        self._engine.set_enabled(self._rule_id, value)
        self.async_write_ha_state()
