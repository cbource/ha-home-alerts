"""Sensor showing the latest alert and a short history."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HomeAlertsConfigEntry
from .const import DOMAIN, SENSOR_HISTORY, SIGNAL_HISTORY
from .engine import AlertEngine


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeAlertsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the last-alert sensor."""
    async_add_entities([LastAlertSensor(entry.runtime_data, entry.entry_id)])


class LastAlertSensor(SensorEntity):
    """The most recent alert, with the last 20 in its attributes."""

    _attr_has_entity_name = True
    _attr_translation_key = "last_alert"
    _attr_icon = "mdi:bell-ring"
    _attr_should_poll = False

    def __init__(self, engine: AlertEngine, entry_id: str) -> None:
        self._engine = engine
        self._entry_id = entry_id
        self._attr_unique_id = f"{entry_id}_last_alert"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Home Alerts",
            entry_type=DeviceEntryType.SERVICE,
            manufacturer="Home Alerts",
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_HISTORY.format(self._entry_id), self._updated
            )
        )

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        if not self._engine.history:
            return None
        last = self._engine.history[0]
        return f"{last['outcome']}: {last['message']}"[:255]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "history": self._engine.history[:SENSOR_HISTORY],
            "held": len(self._engine.held),
            "pc_in_use": self._engine.router.pc_in_use(),
            "watched": sum(self._engine.sizes.values()),
        }
