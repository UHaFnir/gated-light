"""Tests for setup/migration of the Gated Light config entry."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gated_light.const import (
    CONF_ADVANCED,
    CONF_GESTURE_ENABLED,
    CONF_GESTURE_WINDOW,
    CONF_LAMP_ENTITIES,
    CONF_NAME,
    CONF_RELAY_ENTITY,
    DOMAIN,
)

RELAY = "switch.test_relay"
LAMP = "light.test_lamp"


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def test_migrate_v2_entry_drops_probe_leftovers(hass):
    """v2 -> v3: die Probe ist weg, ihre Schluessel duerfen nicht liegenbleiben."""
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "off")
    await hass.async_block_till_done()

    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            CONF_NAME: "Alt",
            CONF_RELAY_ENTITY: RELAY,
            CONF_LAMP_ENTITIES: [LAMP],
            "power_on_mode": "auto",
            "probe_result": {LAMP: {"status": "set_previous", "applied": True}},
        },
        options={CONF_ADVANCED: {}},
        title="Alt",
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 3
    assert "probe_result" not in entry.data
    assert "power_on_mode" not in entry.data
    assert entry.data[CONF_LAMP_ENTITIES] == [LAMP]


async def test_migrate_v1_entry_lifts_single_lamp_to_list(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "off")
    await hass.async_block_till_done()

    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        data={
            CONF_NAME: "Alt",
            CONF_RELAY_ENTITY: RELAY,
            "lamp_entity_id": LAMP,
            "probe_result": {"status": "set_previous"},
        },
        options={CONF_GESTURE_ENABLED: True, CONF_GESTURE_WINDOW: 3.0},
        title="Alt",
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 3
    assert entry.data[CONF_LAMP_ENTITIES] == [LAMP]
    assert "probe_result" not in entry.data
    assert entry.options[CONF_ADVANCED][CONF_GESTURE_WINDOW] == 3.0
