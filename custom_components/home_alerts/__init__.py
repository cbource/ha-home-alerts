"""Home Alerts: device-first alert rules with smart routing."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DESTINATIONS,
    CONF_MESSAGE,
    CONF_PRIORITY,
    CONF_TITLE,
    DEST_SMART,
    DESTINATIONS,
    DOMAIN,
    PRIORITIES,
    SERVICE_SEND,
)
from .engine import AlertEngine

PLATFORMS = [Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type HomeAlertsConfigEntry = ConfigEntry[AlertEngine]

SEND_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_MESSAGE): cv.string,
        vol.Optional(CONF_TITLE, default="Home Alerts"): cv.string,
        vol.Optional(CONF_PRIORITY, default="normal"): vol.In(PRIORITIES),
        vol.Optional(CONF_DESTINATIONS, default=[DEST_SMART]): vol.All(
            cv.ensure_list, [vol.In(DESTINATIONS)]
        ),
        vol.Optional("tag"): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the send action."""

    async def _send(call: ServiceCall) -> ServiceResponse:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
        engine: AlertEngine = entries[0].runtime_data
        tag = call.data.get("tag") or f"send_{int(dt_util.utcnow().timestamp() * 1000)}"
        outcome = await engine.async_deliver(
            call.data[CONF_TITLE],
            call.data[CONF_MESSAGE],
            call.data[CONF_PRIORITY],
            call.data[CONF_DESTINATIONS],
            tag,
        )
        return {"outcome": outcome, "targets": engine.history[0]["targets"]}

    hass.services.async_register(
        DOMAIN, SERVICE_SEND, _send, SEND_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HomeAlertsConfigEntry) -> bool:
    """Set up Home Alerts from a config entry."""
    engine = AlertEngine(hass, entry)
    entry.runtime_data = engine
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    engine.async_start()
    entry.async_on_unload(engine.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: HomeAlertsConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: HomeAlertsConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
