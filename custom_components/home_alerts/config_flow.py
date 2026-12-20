"""Config flow, options flow and the alert-rule wizard for Home Alerts."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import selector

from .conditions import describe
from .const import (
    COND_ABOVE,
    COND_BELOW,
    COND_EVENT,
    COND_NOT_STATE,
    COND_STATE,
    CONDITIONS,
    CONF_CHECKS,
    CONF_CLEAR,
    CONF_CONDITION,
    CONF_COOLDOWN,
    CONF_DESTINATIONS,
    CONF_ENTITY_ID,
    CONF_FOR_MINUTES,
    CONF_MESSAGE,
    CONF_PC_ACTIVE_ENTITY,
    CONF_PC_ACTIVE_STATE,
    CONF_PC_TARGET,
    CONF_PHONE_TARGETS,
    CONF_PRIORITY,
    CONF_QUIET_END,
    CONF_QUIET_MIN_PRIORITY,
    CONF_QUIET_START,
    CONF_TITLE,
    CONF_VALUE,
    DEFAULT_COOLDOWN,
    DEFAULT_QUIET_MIN_PRIORITY,
    DEST_SMART,
    DESTINATIONS,
    DOMAIN,
    PRIORITIES,
    PRIORITY_RANK,
    SUBENTRY_RULE,
)
from .suggest import Suggestion, async_suggest, entity_name

SKIP_NOTIFY = {"send_message", "persistent_notification", "notify"}


def _notify_services(hass: HomeAssistant) -> list[str]:
    """Notify services, phones/agents (mobile_app_*) first."""
    names = [n for n in hass.services.async_services_for_domain("notify") if n not in SKIP_NOTIFY]
    return sorted(names, key=lambda n: (not n.startswith("mobile_app_"), n))


def _select(
    options: list[str], multiple: bool = False, key: str | None = None
) -> selector.Selector:
    config = selector.SelectSelectorConfig(
        options=options,
        multiple=multiple,
        custom_value=key is None,
        mode=selector.SelectSelectorMode.DROPDOWN,
    )
    if key is not None:
        config["translation_key"] = key
    return selector.SelectSelector(config)


def _targets_schema(hass: HomeAssistant) -> vol.Schema:
    services = _notify_services(hass)
    return vol.Schema(
        {
            vol.Required(CONF_PHONE_TARGETS): _select(services, multiple=True),
            vol.Optional(CONF_PC_TARGET): _select(services),
        }
    )


def _pc_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(CONF_PC_ACTIVE_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["binary_sensor", "sensor", "input_boolean"])
            ),
            vol.Required(CONF_PC_ACTIVE_STATE, default="on"): selector.TextSelector(),
        }
    )


def _quiet_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(CONF_QUIET_START): selector.TimeSelector(),
            vol.Optional(CONF_QUIET_END): selector.TimeSelector(),
            vol.Required(CONF_QUIET_MIN_PRIORITY, default=DEFAULT_QUIET_MIN_PRIORITY): _select(
                PRIORITIES, key="priority"
            ),
        }
    )


def guess_pc_entity(hass: HomeAssistant, pc_target: str | None) -> str | None:
    """go-hass-agent names its lock sensor binary_sensor.<device>_screen_lock."""
    if not pc_target:
        return None
    slug = pc_target.removeprefix("notify.").removeprefix("mobile_app_")
    candidate = f"binary_sensor.{slug}_screen_lock"
    return candidate if hass.states.get(candidate) else None


class _SettingsSteps:
    """Steps shared by the config flow and the options flow."""

    hass: HomeAssistant
    _data: dict[str, Any]

    def _defaults(self) -> dict[str, Any]:
        return self._data

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            self._data.update(user_input)
            if not user_input.get(CONF_PC_TARGET):
                self._data.pop(CONF_PC_TARGET, None)
                self._data.pop(CONF_PC_ACTIVE_ENTITY, None)
                return await self.async_step_quiet()
            return await self.async_step_pc()
        schema = self.add_suggested_values_to_schema(_targets_schema(self.hass), self._data)  # type: ignore[attr-defined]
        return self.async_show_form(step_id="user", data_schema=schema)  # type: ignore[attr-defined]

    async def async_step_pc(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            self._data.update(user_input)
            if not user_input.get(CONF_PC_ACTIVE_ENTITY):
                self._data.pop(CONF_PC_ACTIVE_ENTITY, None)
            return await self.async_step_quiet()
        suggested = dict(self._data)
        if not suggested.get(CONF_PC_ACTIVE_ENTITY):
            guess = guess_pc_entity(self.hass, self._data.get(CONF_PC_TARGET))
            if guess:
                suggested[CONF_PC_ACTIVE_ENTITY] = guess
        schema = self.add_suggested_values_to_schema(_pc_schema(), suggested)  # type: ignore[attr-defined]
        return self.async_show_form(step_id="pc", data_schema=schema)  # type: ignore[attr-defined]

    async def async_step_quiet(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            for key in (CONF_QUIET_START, CONF_QUIET_END):
                if not user_input.get(key):
                    self._data.pop(key, None)
            self._data.update(user_input)
            return self._finish()
        schema = self.add_suggested_values_to_schema(_quiet_schema(), self._data)  # type: ignore[attr-defined]
        return self.async_show_form(step_id="quiet", data_schema=schema)  # type: ignore[attr-defined]

    def _finish(self) -> Any:
        raise NotImplementedError


class HomeAlertsConfigFlow(_SettingsSteps, ConfigFlow, domain=DOMAIN):
    """Set up Home Alerts."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(title="Home Alerts", data=self._data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HomeAlertsOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_RULE: RuleFlow}


class HomeAlertsOptionsFlow(_SettingsSteps, OptionsFlow):
    """Change destinations and quiet hours."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self._data = {**self.config_entry.data, **self.config_entry.options}
        return await self.async_step_user()

    def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self._data)


def _delivery_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_TITLE): selector.TextSelector(),
            vol.Required(CONF_PRIORITY): _select(PRIORITIES, key="priority"),
            vol.Required(CONF_DESTINATIONS): _select(
                DESTINATIONS, multiple=True, key="destination"
            ),
            vol.Required(CONF_COOLDOWN): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0,
                    max=1440,
                    step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(CONF_CLEAR): selector.BooleanSelector(),
        }
    )


class RuleFlow(ConfigSubentryFlow):
    """Wizard that creates one alert rule."""

    def __init__(self) -> None:
        self._suggestions: list[Suggestion] = []
        self._checks: list[dict[str, Any]] = []
        self._title = ""
        self._priority = "normal"

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["device", "entity"])

    # -- from a device, with suggestions --------------------------------

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            device_id = user_input["device_id"]
            self._suggestions = async_suggest(
                self.hass, device_id, bool(user_input.get("show_all"))
            )
            if self._suggestions:
                device = dr.async_get(self.hass).async_get(device_id)
                self._title = (device.name_by_user or device.name or "Alert") if device else "Alert"
                return await self.async_step_pick()
            errors["base"] = "no_suggestions"
        schema = vol.Schema(
            {
                vol.Required("device_id"): selector.DeviceSelector(),
                vol.Optional("show_all", default=False): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="device", data_schema=schema, errors=errors)

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = set(user_input.get("suggestions") or [])
            picked = [s for s in self._suggestions if s.key in chosen]
            if picked:
                self._checks = [dict(s.check) for s in picked]
                self._priority = max((s.priority for s in picked), key=PRIORITY_RANK.__getitem__)
                return await self.async_step_delivery()
            errors["base"] = "pick_one"
        default = [s.key for s in self._suggestions if PRIORITY_RANK[s.priority] >= 1] or [
            self._suggestions[0].key
        ]
        schema = vol.Schema(
            {
                vol.Required("suggestions", default=default): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value=s.key, label=s.label)
                            for s in self._suggestions
                        ],
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="pick",
            data_schema=schema,
            errors=errors,
            description_placeholders={"device": self._title},
        )

    # -- any entity, custom condition ------------------------------------

    async def async_step_entity(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            condition = user_input[CONF_CONDITION]
            value = (user_input.get(CONF_VALUE) or "").strip()
            if condition in (COND_STATE, COND_NOT_STATE, COND_ABOVE, COND_BELOW) and not value:
                errors[CONF_VALUE] = "value_required"
            elif condition in (COND_ABOVE, COND_BELOW):
                try:
                    float(value)
                except ValueError:
                    errors[CONF_VALUE] = "value_number"
            if not errors:
                check = {
                    CONF_ENTITY_ID: user_input[CONF_ENTITY_ID],
                    CONF_CONDITION: condition,
                    CONF_VALUE: value or None,
                    CONF_FOR_MINUTES: 0
                    if condition == COND_EVENT
                    else int(user_input.get(CONF_FOR_MINUTES) or 0),
                }
                check[CONF_MESSAGE] = user_input.get(CONF_MESSAGE) or f"{{name}} {describe(check)}"
                self._checks = [check]
                self._title = entity_name(self.hass, check[CONF_ENTITY_ID])
                return await self.async_step_delivery()
        schema = vol.Schema(
            {
                vol.Required(CONF_ENTITY_ID): selector.EntitySelector(),
                vol.Required(CONF_CONDITION, default=COND_STATE): _select(
                    CONDITIONS, key="condition"
                ),
                vol.Optional(CONF_VALUE): selector.TextSelector(),
                vol.Required(CONF_FOR_MINUTES, default=0): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=1440,
                        step=1,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(CONF_MESSAGE): selector.TextSelector(),
            }
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="entity", data_schema=schema, errors=errors)

    # -- delivery (shared) -------------------------------------------------

    def _delivery_defaults(self) -> dict[str, Any]:
        all_events = all(c[CONF_CONDITION] == COND_EVENT for c in self._checks)
        return {
            CONF_TITLE: self._title,
            CONF_PRIORITY: self._priority,
            CONF_DESTINATIONS: [DEST_SMART],
            CONF_COOLDOWN: 1 if all_events else DEFAULT_COOLDOWN,
            CONF_CLEAR: True,
        }

    @staticmethod
    def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
        data = dict(user_input)
        data[CONF_COOLDOWN] = int(data[CONF_COOLDOWN])
        data[CONF_DESTINATIONS] = list(data[CONF_DESTINATIONS]) or [DEST_SMART]
        return data

    async def async_step_delivery(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if user_input is not None:
            data = {**self._clean(user_input), CONF_CHECKS: self._checks}
            return self.async_create_entry(title=data[CONF_TITLE], data=data)
        schema = self.add_suggested_values_to_schema(_delivery_schema(), self._delivery_defaults())
        return self.async_show_form(
            step_id="delivery",
            data_schema=schema,
            description_placeholders={"checks": str(len(self._checks))},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        if user_input is not None:
            data = self._clean(user_input)
            return self.async_update_and_abort(
                self._get_entry(), subentry, title=data[CONF_TITLE], data_updates=data
            )
        current = {**subentry.data, CONF_TITLE: subentry.data.get(CONF_TITLE, subentry.title)}
        schema = self.add_suggested_values_to_schema(_delivery_schema(), current)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            description_placeholders={"checks": str(len(subentry.data.get(CONF_CHECKS, [])))},
        )
