"""Home Alerts: device-first alert rules with smart routing."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import (
    Event,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DESTINATIONS,
    CONF_GROUP,
    CONF_MESSAGE,
    CONF_PRIORITY,
    CONF_TITLE,
    DEST_SMART,
    DESTINATIONS,
    DOMAIN,
    PRIORITIES,
    SERVICE_ACKNOWLEDGE,
    SERVICE_SEND,
)
from .engine import AlertEngine
from .panel import async_update_panel, remove_panel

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
        vol.Optional("data"): dict,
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
            extra=call.data.get("data"),
        )
        return {"outcome": outcome, "targets": engine.history[0]["targets"]}

    hass.services.async_register(
        DOMAIN, SERVICE_SEND, _send, SEND_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )

    async def _ack(call: ServiceCall) -> ServiceResponse:
        stopped = 0
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            stopped += entry.runtime_data.acknowledge(call.data.get("tag"))
        return {"acknowledged": stopped}

    hass.services.async_register(
        DOMAIN,
        SERVICE_ACKNOWLEDGE,
        _ack,
        vol.Schema({vol.Optional("tag"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HomeAlertsConfigEntry) -> bool:
    """Set up Home Alerts from a config entry."""
    engine = AlertEngine(hass, entry)
    entry.runtime_data = engine
    await engine.async_load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    engine.async_start()
    await async_update_panel(hass, {**entry.data, **entry.options})
    entry.async_on_unload(engine.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    if any(rule.get(CONF_GROUP) for rule in engine.rules.values()):
        entry.async_on_unload(_reload_on_new_entities(hass, entry))
    return True


RELOAD_DELAY = 60


@callback
def _reload_on_new_entities(hass: HomeAssistant, entry: HomeAlertsConfigEntry):
    """Group rules pick up new devices: reload a minute after entities are added."""
    pending = None

    @callback
    def _reload(_now) -> None:
        nonlocal pending
        pending = None
        hass.config_entries.async_schedule_reload(entry.entry_id)

    @callback
    def _created(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        nonlocal pending
        if event.data["action"] != "create":
            return
        if pending:
            pending()
        pending = async_call_later(hass, RELOAD_DELAY, _reload)

    unsub = hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _created)

    @callback
    def _stop() -> None:
        unsub()
        if pending:
            pending()

    return _stop


async def _async_reload(hass: HomeAssistant, entry: HomeAlertsConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: HomeAlertsConfigEntry) -> bool:
    """Unload a config entry."""
    await entry.runtime_data.async_flush_prefs()
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        remove_panel(hass)
    return unloaded
