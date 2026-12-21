"""Watch rule entities and send alerts."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .conditions import is_met, is_new_event
from .const import (
    ACK_ACTION_PREFIX,
    COND_EVENT,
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
    CONF_PRIORITY,
    CONF_QUIET_END,
    CONF_QUIET_MIN_PRIORITY,
    CONF_QUIET_START,
    CONF_REPEAT_CRITICAL,
    CONF_TITLE,
    DEFAULT_COOLDOWN,
    DEFAULT_QUIET_MIN_PRIORITY,
    DEFAULT_REPEAT_CRITICAL,
    DEST_SMART,
    DIGEST_MAX_LINES,
    DOMAIN,
    HISTORY_SIZE,
    MAX_REPEATS,
    PRIORITY_RANK,
    SIGNAL_HISTORY,
    STORAGE_VERSION,
    SUBENTRY_RULE,
)
from .group import resolve_group
from .naming import alert_title, check_label, details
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
    acked: bool = False
    repeats: int = 0
    repeat_cancel: CALLBACK_TYPE | None = None
    last_delivery: tuple[str, str, str, list[str]] | None = None

    def stop_repeat(self) -> None:
        if self.repeat_cancel:
            self.repeat_cancel()
            self.repeat_cancel = None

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
        self.digest_time = _parse_time(settings.get(CONF_DIGEST_TIME))
        self.repeat_minutes = int(settings.get(CONF_REPEAT_CRITICAL, DEFAULT_REPEAT_CRITICAL) or 0)
        self.forward_repairs = bool(settings.get(CONF_FORWARD_REPAIRS))
        self.digest: list[dict[str, Any]] = []
        self.repair_sent: dict[str, list[str]] = {}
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
        self._store: Store[list[dict[str, Any]]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.history")
        # Dismissed recommendations and original copies of converted automations.
        self.prefs: dict[str, Any] = {"dismissed": [], "converted": {}}
        self._prefs_store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.prefs")
        self._unsubs: list[Callable[[], None]] = []

    # ---- lifecycle -------------------------------------------------------

    async def async_load(self) -> None:
        """Load the saved history."""
        saved = await self._store.async_load()
        if isinstance(saved, list):
            self.history = saved[:HISTORY_SIZE]
        prefs = await self._prefs_store.async_load()
        if isinstance(prefs, dict):
            self.prefs.update(prefs)

    @callback
    def async_save_prefs(self) -> None:
        """Save dismissed recommendations and converted automations."""
        self._prefs_store.async_delay_save(lambda: self.prefs, 1)

    async def async_flush_prefs(self) -> None:
        """Write the preferences now: a reload must not read an old copy."""
        await self._prefs_store.async_save(self.prefs)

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
        if self.digest_time:
            self._unsubs.append(
                async_track_time_change(
                    self.hass,
                    self.async_send_digest,
                    hour=self.digest_time.hour,
                    minute=self.digest_time.minute,
                    second=self.digest_time.second,
                )
            )
        self._unsubs.append(
            self.hass.bus.async_listen("mobile_app_notification_action", self._on_action)
        )
        if self.forward_repairs:
            self._unsubs.append(
                self.hass.bus.async_listen(ir.EVENT_REPAIRS_ISSUE_REGISTRY_UPDATED, self._on_issue)
            )
        # Let the sensor show the watched count straight away.
        async_dispatcher_send(self.hass, SIGNAL_HISTORY.format(self.entry.entry_id))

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
            cs.stop_repeat()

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
                    cs.stop_repeat()
                    cs.acked = False
                    cs.repeats = 0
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
        extra: dict[str, Any] | None = None,
    ) -> str:
        """Send now, put in the daily summary, or hold until quiet hours end."""
        if self.digest_time and priority == "info":
            self.digest = [d for d in self.digest if d["tag"] != tag]
            self.digest.append(
                {
                    "time": dt_util.now().strftime("%H:%M"),
                    "title": title,
                    "message": message,
                    "tag": tag,
                }
            )
            self._record(rule_id, title, message, "digest", [], priority)
            return "digest"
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
                    "extra": extra,
                }
            )
            self._record(rule_id, title, message, "held", [], priority)
            return "held"
        sent, fallback = await self.router.async_route(
            destinations, title, message, priority, tag, extra
        )
        if on_sent is not None:
            on_sent.sent_to = sent
            on_sent.last_delivery = (title, message, priority, destinations)
            if priority == "critical" and sent:
                self._schedule_repeat(on_sent)
        outcome = ("sent_fallback" if fallback else "sent") if sent else "no_target"
        self._record(rule_id, title, message, outcome, sent, priority)
        return outcome

    def _drop_held(self, tag: str) -> None:
        self.held = [h for h in self.held if h["tag"] != tag]
        self.digest = [d for d in self.digest if d["tag"] != tag]

    # ---- daily summary -----------------------------------------------------

    async def async_send_digest(self, _now: datetime | None = None) -> str:
        """Send the collected info alerts as one notification."""
        items, self.digest = self.digest, []
        if not items:
            return "empty"
        lines = [f"{i['time']} {i['title']}: {i['message']}" for i in items[:DIGEST_MAX_LINES]]
        if len(items) > DIGEST_MAX_LINES:
            lines.append(f"…and {len(items) - DIGEST_MAX_LINES} more")
        title = f"Daily summary ({len(items)})"
        sent, _ = await self.router.async_route(
            [DEST_SMART], title, "\n".join(lines), "info", "digest"
        )
        self._record("", title, f"{len(items)} alerts", "sent" if sent else "no_target", sent)
        return "sent"

    # ---- critical: repeat until acknowledged --------------------------------

    def _schedule_repeat(self, cs: CheckState) -> None:
        cs.stop_repeat()
        if self.repeat_minutes <= 0 or cs.acked or cs.repeats >= MAX_REPEATS:
            return

        @callback
        def _again(_now: datetime) -> None:
            cs.repeat_cancel = None
            if not cs.active or cs.acked or cs.last_delivery is None:
                return
            cs.repeats += 1
            self.hass.async_create_task(self._async_repeat(cs))

        cs.repeat_cancel = async_call_later(
            self.hass, timedelta(minutes=self.repeat_minutes), _again
        )

    async def _async_repeat(self, cs: CheckState) -> None:
        assert cs.last_delivery is not None
        title, message, priority, destinations = cs.last_delivery
        sent, _ = await self.router.async_route(destinations, title, message, priority, cs.tag)
        cs.sent_to = sorted(set(cs.sent_to) | set(sent))
        self._record(cs.rule_id, title, message, f"repeat {cs.repeats}", sent, priority)
        self._schedule_repeat(cs)

    @callback
    def acknowledge(self, tag: str | None = None) -> int:
        """Stop repeating one alert (by tag) or all. Returns how many were stopped."""
        count = 0
        for cs in self.checks.values():
            if (tag is None or cs.tag == tag) and cs.active and not cs.acked:
                cs.acked = True
                cs.stop_repeat()
                count += 1
        if count:
            self._record("", "Acknowledged", tag or "all", "acknowledged", [])
        return count

    @callback
    def _on_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if action.startswith(ACK_ACTION_PREFIX):
            self.acknowledge(action.removeprefix(ACK_ACTION_PREFIX))

    def active_alerts(self) -> list[dict[str, Any]]:
        """Alerts that are currently true, for the sidebar page."""
        return [
            {
                "tag": cs.tag,
                "rule": self.titles.get(cs.rule_id, cs.rule_id),
                "entity_id": cs.check[CONF_ENTITY_ID],
                "name": alert_title(
                    check_label(self.hass, cs.check), details(self.hass, cs.check[CONF_ENTITY_ID])
                ),
                "priority": cs.check.get(CONF_PRIORITY)
                or self.rules[cs.rule_id].get(CONF_PRIORITY, "normal"),
                "acked": cs.acked,
                "notified": bool(cs.sent_to),
            }
            for cs in self.checks.values()
            if cs.active
        ]

    # ---- Home Assistant repairs ------------------------------------------------

    async def _on_issue(self, event: Event) -> None:
        action, domain, issue_id = (
            event.data.get("action"),
            event.data.get("domain"),
            event.data.get("issue_id"),
        )
        tag = f"repair_{domain}_{issue_id}"
        if action == "remove":
            targets = self.repair_sent.pop(tag, [])
            if targets:
                await self.router.async_clear(targets, tag)
            return
        if action != "create":
            return
        issue = ir.async_get(self.hass).async_get_issue(domain, issue_id)
        if issue is None or issue.dismissed_version:
            return
        title = await self._issue_title(issue)
        priority = {"critical": "urgent", "error": "normal"}.get(str(issue.severity), "info")
        sent, _ = await self.router.async_route(
            [DEST_SMART], "Home Assistant repair", title, priority, tag
        )
        self.repair_sent[tag] = sent
        self._record("", "Home Assistant repair", title, "sent" if sent else "no_target", sent)

    async def _issue_title(self, issue: ir.IssueEntry) -> str:
        domain = getattr(issue, "translation_domain", None) or issue.domain
        fallback = f"{issue.domain}: {issue.translation_key or issue.issue_id}"
        if not issue.translation_key:
            return fallback
        try:
            strings = await async_get_translations(
                self.hass, self.hass.config.language, "issues", [domain]
            )
        except Exception:  # noqa: BLE001 - translations are best effort
            return fallback
        text = strings.get(f"component.{domain}.issues.{issue.translation_key}.title")
        if not text:
            return fallback
        for key, value in (issue.translation_placeholders or {}).items():
            text = text.replace("{" + key + "}", str(value))
        return text

    async def _flush_held(self, _now: datetime | None = None) -> None:
        """Quiet hours are over: send what was held (still-true alerts only)."""
        held, self.held = self.held, []
        for item in held:
            cs = self.checks.get(item["tag"])
            sent, _ = await self.router.async_route(
                item["destinations"],
                item["title"],
                item["message"],
                item["priority"],
                item["tag"],
                item.get("extra"),
            )
            if cs is not None:
                cs.sent_to = sent
            self._record(
                item["rule_id"], item["title"], item["message"], "sent", sent, item["priority"]
            )

    def _record(
        self,
        rule_id: str,
        title: str,
        message: str,
        outcome: str,
        targets: list[str],
        priority: str = "",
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
                "priority": priority,
            },
        )
        del self.history[HISTORY_SIZE:]
        self._store.async_delay_save(lambda: self.history, 10)
        async_dispatcher_send(self.hass, SIGNAL_HISTORY.format(self.entry.entry_id))

    def stats(self, days: int = 14) -> dict[str, Any]:
        """Delivered alerts per day and priority, for the Activity chart."""
        today = dt_util.now().date()
        buckets = {
            (today - timedelta(days=offset)).isoformat(): dict.fromkeys(
                ("critical", "urgent", "normal", "info"), 0
            )
            for offset in range(days - 1, -1, -1)
        }
        acknowledged = 0
        for item in self.history:
            if item["outcome"] == "acknowledged":
                acknowledged += 1
                continue
            if not str(item["outcome"]).startswith("sent"):
                continue
            day = dt_util.as_local(dt_util.parse_datetime(item["time"])).date().isoformat()
            if day in buckets:
                bucket = buckets[day]
                prio = item.get("priority") or "normal"
                bucket[prio if prio in bucket else "normal"] += 1
        return {
            "days": [{"date": day, **counts} for day, counts in buckets.items()],
            "total": sum(sum(c.values()) for c in buckets.values()),
            "acknowledged": acknowledged,
        }
