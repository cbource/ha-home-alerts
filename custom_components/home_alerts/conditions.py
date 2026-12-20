"""Decide whether a check's condition is met by an entity state."""

from __future__ import annotations

from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import State

from .const import (
    COND_ABOVE,
    COND_BELOW,
    COND_EVENT,
    COND_NOT_STATE,
    COND_STATE,
    COND_UNAVAILABLE,
    CONF_CONDITION,
    CONF_VALUE,
)

NO_VALUE = (STATE_UNAVAILABLE, STATE_UNKNOWN)


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def is_met(check: dict[str, Any], state: State | None) -> bool:
    """Return True when the check's condition holds for this state.

    Event checks are momentary and handled by the engine, so they are never "met".
    """
    condition = check[CONF_CONDITION]
    if condition == COND_EVENT:
        return False
    if condition == COND_UNAVAILABLE:
        return state is None or state.state == STATE_UNAVAILABLE
    if state is None or state.state in NO_VALUE:
        return False
    value = check.get(CONF_VALUE)
    if condition == COND_STATE:
        return state.state == str(value)
    if condition == COND_NOT_STATE:
        return state.state != str(value)
    current, limit = _number(state.state), _number(value)
    if current is None or limit is None:
        return False
    if condition == COND_ABOVE:
        return current > limit
    if condition == COND_BELOW:
        return current < limit
    return False


def is_new_event(old: State | None, new: State | None) -> bool:
    """Return True when an event entity has just fired."""
    if old is None or new is None:
        return False
    if new.state in NO_VALUE or old.state == STATE_UNAVAILABLE:
        return False
    return new.state != old.state


def describe(check: dict[str, Any]) -> str:
    """Short human text for a check, used in titles and logs."""
    condition = check[CONF_CONDITION]
    value = check.get(CONF_VALUE)
    text = {
        COND_STATE: f"is {value}",
        COND_NOT_STATE: f"is not {value}",
        COND_ABOVE: f"above {value}",
        COND_BELOW: f"below {value}",
        COND_UNAVAILABLE: "unavailable",
        COND_EVENT: "event",
    }.get(condition, condition)
    minutes = check.get("for_minutes") or 0
    return f"{text} for {minutes} min" if minutes else text
