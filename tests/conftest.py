"""Shared fixtures."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryData
from homeassistant.core import HomeAssistant, ServiceCall
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.home_alerts.const import DOMAIN, SUBENTRY_RULE

pytest_plugins = "pytest_homeassistant_custom_component"

PHONE = "mobile_app_phone"
PC = "mobile_app_desktop"
PC_LOCK = "binary_sensor.desktop_screen_lock"

SETTINGS: dict[str, Any] = {
    "phone_targets": [PHONE],
    "pc_target": PC,
    "pc_active_entity": PC_LOCK,
    "pc_active_state": "on",
    "quiet_min_priority": "urgent",
}


def rule(
    checks: list[dict[str, Any]],
    *,
    title: str = "Kitchen leak",
    priority: str = "critical",
    destinations: list[str] | None = None,
    cooldown: int = 30,
    clear: bool = True,
    subentry_id: str = "rule1",
) -> ConfigSubentryData:
    """Build rule subentry data."""
    return ConfigSubentryData(
        data={
            "title": title,
            "priority": priority,
            "destinations": destinations or ["smart"],
            "cooldown_minutes": cooldown,
            "clear_when_resolved": clear,
            "checks": checks,
        },
        subentry_id=subentry_id,
        subentry_type=SUBENTRY_RULE,
        title=title,
        unique_id=None,
    )


def check(
    entity_id: str,
    condition: str = "state",
    value: Any = "on",
    minutes: int = 0,
    message: str = "{name}: water",
) -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "condition": condition,
        "value": value,
        "for_minutes": minutes,
        "message": message,
    }


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow Home Assistant to load the custom integration under test."""


@pytest.fixture
def phone_calls(hass: HomeAssistant) -> list[ServiceCall]:
    return async_mock_service(hass, "notify", PHONE)


@pytest.fixture
def pc_calls(hass: HomeAssistant) -> list[ServiceCall]:
    return async_mock_service(hass, "notify", PC)


@pytest.fixture
async def make_entry(hass: HomeAssistant):
    """Factory that creates and loads an entry with the given rules."""
    created: list[MockConfigEntry] = []

    async def _make(rules: list[ConfigSubentryData], **settings: Any) -> MockConfigEntry:
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Home Alerts",
            data={**SETTINGS, **settings},
            subentries_data=rules,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        created.append(entry)
        return entry

    yield _make
    for entry in created:
        if entry.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entry.entry_id)


@pytest.fixture
async def setup_component(hass: HomeAssistant) -> AsyncGenerator[None]:
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "persistent_notification", {})
    yield
