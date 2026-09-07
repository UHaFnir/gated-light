"""Tests fuer die Geraete-Trigger (Presse ohne eigene Entity)."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.components.device_automation import DeviceAutomationType
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_get_device_automations,
)

from custom_components.gated_light.const import (
    ATTR_EVENT_TYPE,
    CONF_ADVANCED,
    CONF_GESTURE_WINDOW,
    CONF_LAMP_ENTITIES,
    CONF_RELAY_ENTITY,
    DOMAIN,
    EVENT_GATED_LIGHT_PRESS,
    EVENT_TYPE_DOUBLE_PRESS,
    GESTURE_EVENT_TYPES,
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


def _device(hass, entry: MockConfigEntry):
    return dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )


def _device_id(hass, entry: MockConfigEntry) -> str:
    device = _device(hass, entry)
    assert device is not None
    return device.id


async def test_device_exists_before_any_entity(hass):
    """Das Geraet haengt am Config Entry, nicht an einer Entity."""
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)
    device = _device(hass, entry)

    assert device is not None
    assert device.name == entry.title


async def test_all_press_types_are_offered_as_device_triggers(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)
    triggers = await async_get_device_automations(
        hass, DeviceAutomationType.TRIGGER, _device_id(hass, entry)
    )

    offered = {trigger["type"] for trigger in triggers if trigger["domain"] == DOMAIN}
    assert offered == set(GESTURE_EVENT_TYPES)


async def test_double_press_fires_bus_event_with_device_id(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()
    entry = await _setup_entry(hass)

    events = []
    hass.bus.async_listen(EVENT_GATED_LIGHT_PRESS, events.append)

    for state in ("off", "on", "off", "on"):
        hass.states.async_set(RELAY, state)
        await hass.async_block_till_done()
    await asyncio.sleep(0.1)

    assert len(events) == 1
    assert events[0].data == {
        ATTR_DEVICE_ID: _device_id(hass, entry),
        ATTR_EVENT_TYPE: EVENT_TYPE_DOUBLE_PRESS,
    }


async def test_automation_with_device_trigger_runs_on_double_press(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()
    entry = await _setup_entry(hass)

    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "trigger": {
                    "platform": "device",
                    "domain": DOMAIN,
                    "device_id": _device_id(hass, entry),
                    "type": EVENT_TYPE_DOUBLE_PRESS,
                },
                "action": {
                    "event": "gated_light_test_action",
                },
            }
        },
    )
    await hass.async_block_till_done()

    fired = []
    hass.bus.async_listen("gated_light_test_action", fired.append)

    for state in ("off", "on", "off", "on"):
        hass.states.async_set(RELAY, state)
        await hass.async_block_till_done()
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()

    assert len(fired) == 1


async def test_single_press_does_not_run_double_press_automation(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()
    entry = await _setup_entry(hass)

    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "trigger": {
                    "platform": "device",
                    "domain": DOMAIN,
                    "device_id": _device_id(hass, entry),
                    "type": EVENT_TYPE_DOUBLE_PRESS,
                },
                "action": {"event": "gated_light_test_action"},
            }
        },
    )
    await hass.async_block_till_done()

    fired = []
    hass.bus.async_listen("gated_light_test_action", fired.append)

    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()

    assert fired == []
