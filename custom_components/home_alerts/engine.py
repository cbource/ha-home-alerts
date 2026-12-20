"""Watch rule entities and send alerts."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from .conditions import is_met, is_new_event
from .const import (
    COND_EVENT,
    CONF_CHECKS,
    CONF_CLEAR,
    CONF_CONDITION,
    CONF_COOLDOWN,
    CONF_DESTINATIONS,
    CONF_ENTITY_ID,
    CONF_FOR_MINUTES,
    CONF_GROUP,
    CONF_MESSAGE,
    CONF_PRIORITY,
    CONF_QUIET_END,
    CONF_QUIET_MIN_PRIORITY,
    CONF_QUIET_START,
    CONF_TITLE,
    DEFAULT_COOLDOWN,
    DEFAULT_QUIET_MIN_PRIORITY,
    DEST_SMART,
    HISTORY_SIZE,
    PRIORITY_RANK,
    SIGNAL_HISTORY,
    SUBENTRY_RULE,
)
from .group import resolve_group
from .router import Router
from .suggest import entity_name

_LOGGER = logging.getLogger(__name__)


@dataclass
class CheckState:
    """Runtime state of one check."""

    rule_id: str
    key: str
    check: dict[str, Any]
    active: bool = False
    pending: CALLBACK_TYPE | None = None
    last_sent: datetime | None = None
    sent_to: list[str] = field(default_factory=list)

    @property
    def tag(self) -> str:
        return f"{self.rule_id}_{self.key}"


def _parse_time(value: Any) -> time | None:
    if not value:
        return None
    if isinstance(value, time):
        return value
    return dt_util.parse_time(str(value))


def in_quiet_hours(now: time, start: time | None, end: time | None) -> bool:
    """True when now falls inside the quiet window (which may cross midnight)."""
    if start is None or end is None or start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


class AlertEngine:
    """Evaluate every rule of one config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        settings = {**entry.data, **entry.options}
        self.router = Router(hass, settings)
        self.quiet_start = _parse_time(settings.get(CONF_QUIET_START))
        self.quiet_end = _parse_time(settings.get(CONF_QUIET_END))
        self.quiet_min = settings.get(CONF_QUIET_MIN_PRIORITY) or DEFAULT_QUIET_MIN_PRIORITY
        self.rules: dict[str, dict[str, Any]] = {
            sid: dict(sub.data)
            for sid, sub in entry.subentries.items()
            if sub.subentry_type == SUBENTRY_RULE
        }
        self.titles = {sid: sub.title for sid, sub in entry.subentries.items()}
        self.enabled: dict[str, bool] = dict.fromkeys(self.rules, True)
        self.checks: dict[str, CheckState] = {}
        self.sizes: dict[str, int] = {}
        self.held: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self._unsubs: list[Callable[[], None]] = []

    # ---- lifecycle -------------------------------------------------------

    @callback
    def async_start(self) -> None:
        """Start watching entities."""
        by_entity: dict[str, list[CheckState]] = {}
        for rule_id, rule in self.rules.items():
            checks = (
                resolve_group(self.hass, rule[CONF_GROUP])
                if rule.get(CONF_GROUP)
                else rule.get(CONF_CHECKS, [])
            )
            self.sizes[rule_id] = len(checks)
            for index, check in enumerate(checks):
                cs = CheckState(rule_id, str(check.get("key") or index), check)
                self.checks[cs.tag] = cs
                by_entity.setdefault(check[CONF_ENTITY_ID], []).append(cs)
                self._evaluate_initial(cs)
        if by_entity:

            @callback
            def _changed(event: Event[EventStateChangedData]) -> None:
                self._on_change(event, by_entity)

            self._unsubs.append(
                async_track_state_change_event(self.hass, list(by_entity), _changed)
            )
        if self.quiet_end:
            self._unsubs.append(
                async_track_time_change(
                    self.hass,
                    self._flush_held,
                    hour=self.quiet_end.hour,
                    minute=self.quiet_end.minute,
                    second=self.quiet_end.second,
                )
            )

    @callback
    def async_stop(self) -> None:
        """Stop watching and cancel timers."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        for cs in self.checks.values():
            if cs.pending:
                cs.pending()
                cs.pending = None

    @callback
    def set_enabled(self, rule_id: str, enabled: bool) -> None:
        """Turn a rule on or off (from its switch)."""
        self.enabled[rule_id] = enabled

    # ---- evaluation ------------------------------------------------------

    def _evaluate_initial(self, cs: CheckState) -> None:
        """At start-up, avoid re-sending alerts that were true before a restart."""
        if cs.check[CONF_CONDITION] == COND_EVENT:
            return
        # Already true (or not loaded yet) when HA starts: it was either reported
        # before the restart or is a start-up blip. Treat it as known, so restarts
        # and updates do not produce a burst of repeat alerts.
        if is_met(cs.check, self.hass.states.get(cs.check[CONF_ENTITY_ID])):
            cs.active = True

    @callback
    def _on_change(
        self, event: Event[EventStateChangedData], by_entity: dict[str, list[CheckState]]
    ) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        for cs in by_entity.get(event.data["entity_id"], []):
            if cs.check[CONF_CONDITION] == COND_EVENT:
                if is_new_event(old, new):
                    self.hass.async_create_task(self._async_fire(cs, momentary=True))
                continue
            if is_met(cs.check, new):
                if not cs.active and cs.pending is None:
                    if int(cs.check.get(CONF_FOR_MINUTES) or 0) > 0:
                        self._schedule(cs)
                    else:
                        cs.active = True
                        self.hass.async_create_task(self._async_fire(cs))
            else:
                if cs.pending:
                    cs.pending()
                    cs.pending = None
                if cs.active:
                    cs.active = False
                    self._drop_held(cs.tag)
                    if self.rules[cs.rule_id].get(CONF_CLEAR, True) and cs.sent_to:
                        targets, cs.sent_to = cs.sent_to, []
                        self.hass.async_create_task(self.router.async_clear(targets, cs.tag))

    def _schedule(self, cs: CheckState) -> None:
        minutes = int(cs.check.get(CONF_FOR_MINUTES) or 0)

        @callback
        def _due(_now: datetime) -> None:
            cs.pending = None
            if is_met(cs.check, self.hass.states.get(cs.check[CONF_ENTITY_ID])):
                cs.active = True
                self.hass.async_create_task(self._async_fire(cs))

        cs.pending = async_call_later(self.hass, timedelta(minutes=minutes), _due)

    # ---- sending ---------------------------------------------------------

    def _format(self, cs: CheckState) -> str:
        entity_id = cs.check[CONF_ENTITY_ID]
        state = self.hass.states.get(entity_id)
        unit = state.attributes.get("unit_of_measurement", "") if state else ""
        text = cs.check.get(CONF_MESSAGE) or "{name}"
        return (
            text.replace("{name}", entity_name(self.hass, entity_id))
            .replace("{state}", state.state if state else "unknown")
            .replace("{unit}", f" {unit}" if unit and unit != "%" else unit or "")
        )

    async def _async_fire(self, cs: CheckState, momentary: bool = False) -> None:
        rule = self.rules[cs.rule_id]
        if not self.enabled.get(cs.rule_id, True):
            self._record(cs.rule_id, "", "", "disabled", [])
            return
        now = dt_util.utcnow()
        cooldown = timedelta(minutes=int(rule.get(CONF_COOLDOWN, DEFAULT_COOLDOWN) or 0))
        message = self._format(cs)
        title = rule.get(CONF_TITLE) or self.titles.get(cs.rule_id, "Home Alerts")
        if cs.last_sent and now - cs.last_sent < cooldown:
            self._record(cs.rule_id, title, message, "cooldown", [])
            return
        cs.last_sent = now
        await self.async_deliver(
            title,
            message,
            cs.check.get(CONF_PRIORITY) or rule.get(CONF_PRIORITY, "normal"),
            rule.get(CONF_DESTINATIONS) or [DEST_SMART],
            cs.tag,
            rule_id=cs.rule_id,
            on_sent=None if momentary else cs,
        )

    def _quiet_now(self) -> bool:
        return in_quiet_hours(dt_util.now().time(), self.quiet_start, self.quiet_end)

    async def async_deliver(
        self,
        title: str,
        message: str,
        priority: str,
        destinations: list[str],
        tag: str,
        rule_id: str = "",
        on_sent: CheckState | None = None,
    ) -> str:
        """Send now, or hold until quiet hours end. Returns the outcome."""
        if self._quiet_now() and PRIORITY_RANK.get(priority, 1) < PRIORITY_RANK.get(
            self.quiet_min, 2
        ):
            self.held = [h for h in self.held if h["tag"] != tag]
            self.held.append(
                {
                    "title": title,
                    "message": message,
                    "priority": priority,
                    "destinations": destinations,
                    "tag": tag,
                    "rule_id": rule_id,
                }
            )
            self._record(rule_id, title, message, "held", [])
            return "held"
        sent, fallback = await self.router.async_route(destinations, title, message, priority, tag)
        if on_sent is not None:
            on_sent.sent_to = sent
        outcome = ("sent_fallback" if fallback else "sent") if sent else "no_target"
        self._record(rule_id, title, message, outcome, sent)
        return outcome

    def _drop_held(self, tag: str) -> None:
        self.held = [h for h in self.held if h["tag"] != tag]

    async def _flush_held(self, _now: datetime | None = None) -> None:
        """Quiet hours are over: send what was held (still-true alerts only)."""
        held, self.held = self.held, []
        for item in held:
            cs = self.checks.get(item["tag"])
            sent, _ = await self.router.async_route(
                item["destinations"], item["title"], item["message"], item["priority"], item["tag"]
            )
            if cs is not None:
                cs.sent_to = sent
            self._record(item["rule_id"], item["title"], item["message"], "sent", sent)

    def _record(
        self, rule_id: str, title: str, message: str, outcome: str, targets: list[str]
    ) -> None:
        self.history.insert(
            0,
            {
                "time": dt_util.utcnow().isoformat(),
                "rule": self.titles.get(rule_id, rule_id or "send action"),
                "title": title,
                "message": message,
                "outcome": outcome,
                "targets": targets,
            },
        )
        del self.history[HISTORY_SIZE:]
        async_dispatcher_send(self.hass, SIGNAL_HISTORY.format(self.entry.entry_id))
