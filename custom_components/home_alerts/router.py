"""Decide where a notification goes and send or clear it."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
    ACK_ACTION_PREFIX,
    CONF_PC_ACTIVE_ENTITY,
    CONF_PC_ACTIVE_STATE,
    CONF_PC_TARGET,
    CONF_PHONE_TARGETS,
    DEST_IN_APP,
    DEST_PC,
    DEST_PHONE,
    DEST_SMART,
    IOS_LEVEL,
)

_LOGGER = logging.getLogger(__name__)

IN_APP = "in_app"


def _service(target: str) -> str:
    """Accept 'notify.x' or 'x' and return 'x'."""
    return target.removeprefix("notify.")


class Router:
    """Resolve destinations to notify services."""

    def __init__(self, hass: HomeAssistant, settings: dict[str, Any]) -> None:
        self.hass = hass
        self.phones = [_service(t) for t in settings.get(CONF_PHONE_TARGETS) or []]
        pc = settings.get(CONF_PC_TARGET)
        self.pc = _service(pc) if pc else None
        self.pc_entity = settings.get(CONF_PC_ACTIVE_ENTITY)
        self.pc_state = str(settings.get(CONF_PC_ACTIVE_STATE) or "on")

    def pc_in_use(self) -> bool:
        """True when the PC is on and in use (e.g. screen unlocked)."""
        if not self.pc or not self.hass.services.has_service("notify", self.pc):
            return False
        if not self.pc_entity:
            return True
        state = self.hass.states.get(self.pc_entity)
        return state is not None and state.state == self.pc_state

    def targets(self, destinations: list[str], priority: str) -> list[str]:
        """Return target ids: 'phone:<svc>', 'pc:<svc>' or 'in_app'."""
        result: list[str] = []

        def add(item: str) -> None:
            if item not in result:
                result.append(item)

        for dest in destinations:
            if dest == DEST_IN_APP:
                add(IN_APP)
            elif dest == DEST_PHONE:
                for phone in self.phones:
                    add(f"phone:{phone}")
            elif dest == DEST_PC and self.pc:
                add(f"pc:{self.pc}")
            elif dest == DEST_SMART:
                if self.pc_in_use():
                    add(f"pc:{self.pc}")
                    # Critical alerts always reach the phone as well.
                    if priority == "critical":
                        for phone in self.phones:
                            add(f"phone:{phone}")
                else:
                    for phone in self.phones:
                        add(f"phone:{phone}")
        return result

    async def _notify(self, service: str, data: dict[str, Any]) -> bool:
        if not self.hass.services.has_service("notify", service):
            _LOGGER.warning("notify.%s does not exist, skipping", service)
            return False
        try:
            await self.hass.services.async_call("notify", service, data, blocking=True)
        except HomeAssistantError as err:
            _LOGGER.warning("notify.%s failed: %s", service, err)
            return False
        return True

    async def async_send(
        self,
        targets: list[str],
        title: str,
        message: str,
        priority: str,
        tag: str,
        extra: dict[str, Any] | None = None,
    ) -> list[str]:
        """Send to every target and return the ones that worked."""
        sent: list[str] = []
        for target in targets:
            if target == IN_APP:
                await self.hass.services.async_call(
                    "persistent_notification",
                    "create",
                    {"title": title, "message": message, "notification_id": f"home_alerts_{tag}"},
                    blocking=True,
                )
                sent.append(target)
                continue
            kind, service = target.split(":", 1)
            data: dict[str, Any] = {"title": title, "message": message}
            if kind == "phone":
                push: dict[str, Any] = {"interruption-level": IOS_LEVEL.get(priority, "active")}
                if priority == "critical":
                    push["sound"] = {"name": "default", "critical": 1, "volume": 1.0}
                    data_actions = [{"action": f"{ACK_ACTION_PREFIX}{tag}", "title": "Got it"}]
                else:
                    data_actions = None
                # tag (iOS: apns-collapse-id via "tag") lets a later message replace or clear it.
                payload: dict[str, Any] = {
                    k: v for k, v in (extra or {}).items() if k not in ("push", "tag")
                }
                payload.update({"tag": tag, "push": {**(extra or {}).get("push", {}), **push}})
                payload.setdefault("group", "home_alerts")
                actions = list(payload.get("actions") or []) + (data_actions or [])
                if actions:
                    payload["actions"] = actions
                data["data"] = payload
            if await self._notify(service, data):
                sent.append(target)
        return sent

    async def async_route(
        self,
        destinations: list[str],
        title: str,
        message: str,
        priority: str,
        tag: str,
        extra: dict[str, Any] | None = None,
    ) -> tuple[list[str], bool]:
        """Resolve and send. Smart falls back to the phones when the PC cannot be reached.

        Returns the targets that worked and whether the fallback was used.
        """
        targets = self.targets(destinations, priority)
        sent = await self.async_send(targets, title, message, priority, tag, extra)
        pc_failed = any(t.startswith("pc:") and t not in sent for t in targets)
        if DEST_SMART in destinations and pc_failed:
            phones = [f"phone:{p}" for p in self.phones if f"phone:{p}" not in targets]
            if phones:
                _LOGGER.info("PC unreachable, sending to the phones instead")
                sent += await self.async_send(phones, title, message, priority, tag, extra)
                return sent, True
        return sent, False

    async def async_clear(self, targets: list[str], tag: str) -> None:
        """Remove a notification that is no longer true."""
        for target in targets:
            if target == IN_APP:
                await self.hass.services.async_call(
                    "persistent_notification",
                    "dismiss",
                    {"notification_id": f"home_alerts_{tag}"},
                    blocking=True,
                )
            elif target.startswith("phone:"):
                await self._notify(
                    target.split(":", 1)[1],
                    {"message": "clear_notification", "data": {"tag": tag}},
                )
