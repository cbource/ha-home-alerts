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
    CONF_DIGEST_TIME,
    CONF_ENTITY_ID,
    CONF_FOR_MINUTES,
    CONF_FORWARD_REPAIRS,
    CONF_GROUP,
    CONF_MESSAGE,
    CONF_PC_ACTIVE_ENTITY,
    CONF_PC_ACTIVE_STATE,
    CONF_PC_TARGET,
    CONF_PHONE_TARGETS,
    CONF_PRIORITY,
    CONF_QUIET_END,
    CONF_QUIET_MIN_PRIORITY,
    CONF_QUIET_START,
    CONF_REPEAT_CRITICAL,
    CONF_SIDEBAR,
    CONF_TITLE,
    CONF_VALUE,
    DEFAULT_COOLDOWN,
    DEFAULT_QUIET_MIN_PRIORITY,
    DEFAULT_REPEAT_CRITICAL,
    DEST_SMART,
    DESTINATIONS,
    DOMAIN,
    PRIORITIES,
    PRIORITY_RANK,
    SUBENTRY_RULE,
)
from .group import (
    CONF_AREAS,
    CONF_EXCLUDE_ENTITIES,
    CONF_EXCLUDE_LABELS,
    CONF_INCLUDE_ENTITIES,
    CONF_KIND,
    CONF_LABELS,
    CONF_THRESHOLD,
    GROUP_BATTERY,
    GROUP_KINDS,
    default_exclude_labels,
    resolve_group,
)
from .naming import (
    CATEGORIES,
    CONF_CATEGORY,
    KIND_CATEGORY,
    device_rule_title,
    infer_category,
    rule_title,
)
from .suggest import Suggestion, async_suggest, async_uncovered, entity_name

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
            vol.Optional(CONF_DIGEST_TIME): selector.TimeSelector(),
            vol.Required(CONF_REPEAT_CRITICAL, default=DEFAULT_REPEAT_CRITICAL): _minutes(),
            vol.Required(CONF_FORWARD_REPAIRS, default=False): selector.BooleanSelector(),
            vol.Required(CONF_SIDEBAR, default=True): selector.BooleanSelector(),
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
            for key in (CONF_QUIET_START, CONF_QUIET_END, CONF_DIGEST_TIME):
                if not user_input.get(key):
                    self._data.pop(key, None)
            self._data.update(user_input)
            if CONF_REPEAT_CRITICAL in self._data:
                self._data[CONF_REPEAT_CRITICAL] = int(self._data[CONF_REPEAT_CRITICAL])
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
            vol.Optional(CONF_CATEGORY): _select(list(CATEGORIES), key="category"),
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
    """Wizard that creates or edits one alert rule."""

    def __init__(self) -> None:
        self._suggestions: list[Suggestion] = []
        self._checks: list[dict[str, Any]] = []
        self._group: dict[str, Any] | None = None
        self._title = ""
        self._device_name: str | None = None
        self._priority = "normal"
        self._edit_index = 0
        self._edited: list[dict[str, Any]] = []

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self.async_show_menu(
            step_id="user", menu_options=["device", "entity", "group", "scan"]
        )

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
                self._device_name = (
                    (device.name_by_user or device.name or "Alert") if device else "Alert"
                )
                return await self.async_step_pick()
            errors["base"] = "no_suggestions"
        schema = vol.Schema(
            {
                vol.Required("device_id"): selector.DeviceSelector(),
                vol.Optional("show_all", default=False): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="device", data_schema=schema, errors=errors)

    def _pick_schema(self, default: list[str]) -> vol.Schema:
        return vol.Schema(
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

    def _take(self, user_input: dict[str, Any]) -> bool:
        chosen = set(user_input.get("suggestions") or [])
        picked = [s for s in self._suggestions if s.key in chosen]
        if not picked:
            return False
        self._checks = [dict(s.check) for s in picked]
        self._priority = max((s.priority for s in picked), key=PRIORITY_RANK.__getitem__)
        labels = [s.template.label for s in picked]
        if self._device_name:
            self._title = device_rule_title(self._device_name, labels)
        else:
            cats = {KIND_CATEGORY.get(s.template.kind, "other") for s in picked}
            cat = cats.pop() if len(cats) == 1 else "other"
            self._title = rule_title(self.hass, cat, self._checks)
            if cat == "other":
                self._title = f"Important alerts: {self._title.split(': ', 1)[-1]}"
        return True

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if self._take(user_input):
                return await self.async_step_delivery()
            errors["base"] = "pick_one"
        default = [s.key for s in self._suggestions if PRIORITY_RANK[s.priority] >= 1] or [
            self._suggestions[0].key
        ]
        return self.async_show_form(
            step_id="pick",
            data_schema=self._pick_schema(default),
            errors=errors,
            description_placeholders={"device": self._device_name or ""},
        )

    # -- whole-home scan -------------------------------------------------

    async def async_step_scan(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if self._take(user_input):
                return await self.async_step_delivery()
            errors["base"] = "pick_one"
        else:
            found = async_uncovered(self.hass, self._get_entry())
            if not found:
                return self.async_abort(reason="nothing_to_add")
            self._suggestions = found[:200]
        return self.async_show_form(
            step_id="scan",
            data_schema=self._pick_schema([s.key for s in self._suggestions]),
            errors=errors,
            description_placeholders={"count": str(len(self._suggestions))},
        )

    # -- any entity, custom condition ------------------------------------

    async def async_step_entity(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            condition = user_input[CONF_CONDITION]
            value = (user_input.get(CONF_VALUE) or "").strip()
            errors = _value_errors(condition, value)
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
                self._title = f"{entity_name(self.hass, check[CONF_ENTITY_ID])} {describe(check)}"
                return await self.async_step_delivery()
        schema = vol.Schema(
            {
                vol.Required(CONF_ENTITY_ID): selector.EntitySelector(),
                vol.Required(CONF_CONDITION, default=COND_STATE): _select(
                    CONDITIONS, key="condition"
                ),
                vol.Optional(CONF_VALUE): selector.TextSelector(),
                vol.Required(CONF_FOR_MINUTES, default=0): _minutes(),
                vol.Optional(CONF_MESSAGE): selector.TextSelector(),
            }
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="entity", data_schema=schema, errors=errors)

    # -- group rule ---------------------------------------------------------

    def _group_schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_KIND): _select(GROUP_KINDS, key="group_kind"),
                vol.Required(CONF_THRESHOLD): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1,
                        max=99,
                        step=1,
                        unit_of_measurement="%",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(CONF_FOR_MINUTES): _minutes(),
                vol.Optional(CONF_AREAS): selector.AreaSelector(
                    selector.AreaSelectorConfig(multiple=True)
                ),
                vol.Optional(CONF_LABELS): selector.LabelSelector(
                    selector.LabelSelectorConfig(multiple=True)
                ),
                vol.Optional(CONF_EXCLUDE_LABELS): selector.LabelSelector(
                    selector.LabelSelectorConfig(multiple=True)
                ),
                vol.Optional(CONF_INCLUDE_ENTITIES): selector.EntitySelector(
                    selector.EntitySelectorConfig(multiple=True)
                ),
                vol.Optional(CONF_EXCLUDE_ENTITIES): selector.EntitySelector(
                    selector.EntitySelectorConfig(multiple=True)
                ),
            }
        )

    @staticmethod
    def _clean_group(user_input: dict[str, Any]) -> dict[str, Any]:
        return {
            CONF_KIND: user_input[CONF_KIND],
            CONF_THRESHOLD: int(user_input.get(CONF_THRESHOLD) or 20),
            CONF_FOR_MINUTES: int(user_input.get(CONF_FOR_MINUTES) or 0),
            CONF_AREAS: list(user_input.get(CONF_AREAS) or []),
            CONF_LABELS: list(user_input.get(CONF_LABELS) or []),
            CONF_EXCLUDE_LABELS: list(user_input.get(CONF_EXCLUDE_LABELS) or []),
            CONF_INCLUDE_ENTITIES: list(user_input.get(CONF_INCLUDE_ENTITIES) or []),
            CONF_EXCLUDE_ENTITIES: list(user_input.get(CONF_EXCLUDE_ENTITIES) or []),
        }

    async def async_step_group(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            group = self._clean_group(user_input)
            self._checks = resolve_group(self.hass, group)
            if self._checks:
                self._group = group
                if group[CONF_KIND] == GROUP_BATTERY:
                    self._title = f"Any battery below {group[CONF_THRESHOLD]} %"
                    self._priority = "info"
                else:
                    self._title = f"Any device offline for {group[CONF_FOR_MINUTES]} min"
                    self._priority = "normal"
                return await self.async_step_delivery()
            errors["base"] = "group_empty"
        defaults = {
            CONF_KIND: GROUP_BATTERY,
            CONF_THRESHOLD: 20,
            CONF_FOR_MINUTES: 30,
            CONF_EXCLUDE_LABELS: default_exclude_labels(self.hass),
            **(user_input or {}),
        }
        schema = self.add_suggested_values_to_schema(self._group_schema(), defaults)
        return self.async_show_form(step_id="group", data_schema=schema, errors=errors)

    # -- delivery (shared) -------------------------------------------------

    def _delivery_defaults(self) -> dict[str, Any]:
        all_events = all(c[CONF_CONDITION] == COND_EVENT for c in self._checks)
        data = {CONF_GROUP: self._group} if self._group else {"checks": self._checks}
        return {
            CONF_TITLE: self._title,
            CONF_CATEGORY: infer_category(self.hass, data),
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
            data = self._clean(user_input)
            if self._group is not None:
                data[CONF_GROUP] = self._group
                data[CONF_CHECKS] = []
            else:
                data[CONF_CHECKS] = self._checks
            return self.async_create_entry(title=data[CONF_TITLE], data=data)
        schema = self.add_suggested_values_to_schema(_delivery_schema(), self._delivery_defaults())
        return self.async_show_form(
            step_id="delivery",
            data_schema=schema,
            description_placeholders={"checks": str(len(self._checks))},
        )

    # -- reconfigure ---------------------------------------------------------

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        second = "edit_group" if subentry.data.get(CONF_GROUP) else "edit_checks"
        return self.async_show_menu(step_id="reconfigure", menu_options=["edit_delivery", second])

    async def async_step_edit_delivery(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        if user_input is not None:
            data = self._clean(user_input)
            return self.async_update_and_abort(
                self._get_entry(), subentry, title=data[CONF_TITLE], data_updates=data
            )
        current = {
            **subentry.data,
            CONF_TITLE: subentry.data.get(CONF_TITLE, subentry.title),
            CONF_CATEGORY: infer_category(self.hass, dict(subentry.data)),
        }
        schema = self.add_suggested_values_to_schema(_delivery_schema(), current)
        return self.async_show_form(step_id="edit_delivery", data_schema=schema)

    async def async_step_edit_group(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            group = self._clean_group(user_input)
            if resolve_group(self.hass, group):
                return self.async_update_and_abort(
                    self._get_entry(), subentry, data_updates={CONF_GROUP: group}
                )
            errors["base"] = "group_empty"
        current = {**subentry.data[CONF_GROUP], **(user_input or {})}
        schema = self.add_suggested_values_to_schema(self._group_schema(), current)
        return self.async_show_form(step_id="edit_group", data_schema=schema, errors=errors)

    async def async_step_edit_checks(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        checks: list[dict[str, Any]] = list(subentry.data.get(CONF_CHECKS, []))
        errors: dict[str, str] = {}
        if user_input is not None:
            check = dict(checks[self._edit_index])
            value = str(user_input.get(CONF_VALUE) or "").strip()
            errors = {} if user_input.get("remove") else _value_errors(check[CONF_CONDITION], value)
            if not errors:
                if not user_input.get("remove"):
                    if check[CONF_CONDITION] not in (COND_EVENT, "unavailable"):
                        check[CONF_VALUE] = (
                            float(value)
                            if check[CONF_CONDITION] in (COND_ABOVE, COND_BELOW)
                            else value
                        )
                    check[CONF_FOR_MINUTES] = int(user_input.get(CONF_FOR_MINUTES) or 0)
                    check[CONF_PRIORITY] = user_input[CONF_PRIORITY]
                    check[CONF_MESSAGE] = user_input.get(CONF_MESSAGE) or check.get(CONF_MESSAGE)
                    self._edited.append(check)
                self._edit_index += 1
                if self._edit_index >= len(checks):
                    if not self._edited:
                        return self.async_abort(reason="all_removed")
                    return self.async_update_and_abort(
                        self._get_entry(), subentry, data_updates={CONF_CHECKS: self._edited}
                    )
        check = checks[self._edit_index]
        current = {
            CONF_VALUE: "" if check.get(CONF_VALUE) is None else str(check[CONF_VALUE]),
            CONF_FOR_MINUTES: check.get(CONF_FOR_MINUTES, 0),
            CONF_PRIORITY: check.get(CONF_PRIORITY) or subentry.data.get(CONF_PRIORITY, "normal"),
            CONF_MESSAGE: check.get(CONF_MESSAGE, ""),
            "remove": False,
        }
        schema = vol.Schema(
            {
                vol.Optional(CONF_VALUE): selector.TextSelector(),
                vol.Required(CONF_FOR_MINUTES): _minutes(),
                vol.Required(CONF_PRIORITY): _select(PRIORITIES, key="priority"),
                vol.Optional(CONF_MESSAGE): selector.TextSelector(),
                vol.Required("remove"): selector.BooleanSelector(),
            }
        )
        schema = self.add_suggested_values_to_schema(schema, current)
        return self.async_show_form(
            step_id="edit_checks",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "entity": entity_name(self.hass, check[CONF_ENTITY_ID]),
                "condition": describe(check),
                "number": str(self._edit_index + 1),
                "total": str(len(checks)),
            },
        )


def _minutes() -> selector.Selector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0,
            max=1440,
            step=1,
            unit_of_measurement="min",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _value_errors(condition: str, value: str) -> dict[str, str]:
    if condition in (COND_STATE, COND_NOT_STATE, COND_ABOVE, COND_BELOW) and not value:
        return {CONF_VALUE: "value_required"}
    if condition in (COND_ABOVE, COND_BELOW):
        try:
            float(value)
        except ValueError:
            return {CONF_VALUE: "value_number"}
    return {}
