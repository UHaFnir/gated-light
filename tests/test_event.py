"""Integration-level tests for the Gated Light event entity (Phase 3)."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gated_light.const import (
    CONF_ADVANCED,
    CONF_GESTURE_WINDOW,
    CONF_LAMP_ENTITIES,
    CONF_RELAY_ENTITY,
    DOMAIN,
    EVENT_TYPE_DOUBLE_PRESS,
)

RELAY = "switch.test_relay"
LAMP = "light.test_lamp"


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def _setup_entry(hass) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={CONF_RELAY_ENTITY: RELAY, CONF_LAMP_ENTITIES: [LAMP]},
        options={CONF_ADVANCED: {CONF_GESTURE_WINDOW: 0.05}},
        title="Gated Light (test)",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_event_entity_is_hidden_by_default(hass):
    """Der normale Weg zur Presse sind Geraete-Trigger und Geraete-Logbuch --
    die Entity existiert nur noch fuer den Zeitstempel und bleibt ausgeblendet."""
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()
    await _setup_entry(hass)

    ent_reg = er.async_get(hass)
    event_entity_id = hass.states.async_entity_ids("event")[0]
    registry_entry = ent_reg.async_get(event_entity_id)

    assert registry_entry.hidden_by is er.RegistryEntryHider.INTEGRATION
    # Ausgeblendet, nicht deaktiviert: Zustand und Automatisierungen funktionieren.
    assert registry_entry.disabled_by is None


async def test_double_press_triggers_event_entity(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()
    await _setup_entry(hass)

    event_entity_id = hass.states.async_entity_ids("event")[0]
    assert hass.states.get(event_entity_id).state == "unknown"

    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()
    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()
    await asyncio.sleep(0.1)

    state = hass.states.get(event_entity_id)
    assert state.attributes["event_type"] == EVENT_TYPE_DOUBLE_PRESS
