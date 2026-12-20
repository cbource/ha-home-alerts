"""Condition evaluation."""

from homeassistant.core import State

from custom_components.home_alerts.conditions import describe, is_met, is_new_event


def _c(condition, value=None):
    return {"condition": condition, "value": value}


def test_state_and_not_state() -> None:
    assert is_met(_c("state", "on"), State("binary_sensor.x", "on"))
    assert not is_met(_c("state", "on"), State("binary_sensor.x", "off"))
    assert is_met(_c("not_state", "home"), State("person.x", "away"))


def test_numbers() -> None:
    assert is_met(_c("below", 20), State("sensor.b", "15"))
    assert not is_met(_c("below", 20), State("sensor.b", "25"))
    assert is_met(_c("above", "1200"), State("sensor.co2", "1300"))
    assert not is_met(_c("above", 5), State("sensor.x", "abc"))


def test_unavailable_never_matches_other_conditions() -> None:
    assert not is_met(_c("state", "off"), State("binary_sensor.x", "unavailable"))
    assert not is_met(_c("below", 20), State("sensor.b", "unknown"))
    assert is_met(_c("unavailable"), State("sensor.b", "unavailable"))
    assert is_met(_c("unavailable"), None)
    assert not is_met(_c("unavailable"), State("sensor.b", "3"))


def test_events() -> None:
    old, new = (
        State("event.door", "2026-12-20T10:00:00"),
        State("event.door", "2026-12-20T10:05:00"),
    )
    assert is_new_event(old, new)
    assert not is_new_event(None, new)
    assert not is_new_event(State("event.door", "unavailable"), new)
    assert not is_met(_c("event"), new)


def test_describe() -> None:
    assert (
        describe({"condition": "state", "value": "open", "for_minutes": 10}) == "is open for 10 min"
    )
    assert describe({"condition": "unavailable"}) == "unavailable"
