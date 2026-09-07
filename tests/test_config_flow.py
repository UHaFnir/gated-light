"""Tests for the Gated Light config flow.

Der Flow fasst seit dem Wegfall der Probe (SPEC.md Abschnitt 1) keine Hardware
mehr an: er sammelt die Auswahl ein und legt den Entry an. Ein
Bestaetigungsschritt erscheint nur noch bei einer echten Warnung.
"""

from __future__ import annotations

import pytest
from homeassistant import config_entries, data_entry_flow
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gated_light.const import (
    CONF_ADVANCED,
    CONF_DOUBLE_PRESS_FULL_BRIGHTNESS,
    CONF_ENSURE_LIGHT_ON,
    CONF_GESTURE_ENABLED,
    CONF_GESTURE_WINDOW,
    CONF_LAMP_ENTITIES,
    CONF_NAME,
    CONF_RELAY_ENTITY,
    CONF_SHOW_LAMPS,
    CONF_SHOW_RELAY,
    DOMAIN,
)

RELAY = "switch.test_relay"
LAMP = "light.test_lamp"
LAMP2 = "light.test_lamp_2"


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(enable_custom_integrations):
    yield


def _submission(
    *,
    name: str = "Test Light",
    relay: str = RELAY,
    lamps: list[str] | None = None,
    ensure_light_on: bool = True,
    show_lamps: bool = False,
    show_relay: bool = False,
    advanced: dict | None = None,
) -> dict:
    return {
        CONF_NAME: name,
        CONF_RELAY_ENTITY: relay,
        CONF_LAMP_ENTITIES: lamps or [LAMP],
        CONF_ENSURE_LIGHT_ON: ensure_light_on,
        CONF_SHOW_LAMPS: show_lamps,
        CONF_SHOW_RELAY: show_relay,
        CONF_ADVANCED: advanced or {},
    }


async def _start_flow(hass, **kwargs):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "off")
    hass.states.async_set(LAMP2, "off")
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], _submission(**kwargs)
    )


async def test_user_step_skips_discovery_and_goes_straight_to_manual(hass):
    """Discovery ist testweise deaktiviert (zu langsam/zu wenig Treffer)."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    assert result["type"] == data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "manual"


async def test_same_entity_shows_error(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _submission(relay=LAMP, lamps=[LAMP])
    )

    assert result["type"] == data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "same_entity"}


async def test_creates_entry_without_confirm_step(hass):
    """Ohne Warnung kein Zwischenschritt -- es gibt nichts mehr zu berichten.

    Der frueher hier gezeigte Probe-Report ist mit der Probe entfallen; die
    Reset-Schwellen-Warnung greift nur bei kuratierten Profilen (PROFILES ist
    leer, SPEC.md Abschnitt 8).
    """
    result = await _start_flow(hass)

    assert result["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test Light"
    assert result["data"][CONF_RELAY_ENTITY] == RELAY
    assert result["data"][CONF_LAMP_ENTITIES] == [LAMP]
    assert result["options"][CONF_ENSURE_LIGHT_ON] is True
    assert result["options"][CONF_SHOW_LAMPS] is False
    assert result["options"][CONF_SHOW_RELAY] is False


async def test_entry_data_carries_no_hardware_state(hass):
    """Regression: nichts im Entry, was aus fremder Hardware stammt."""
    result = await _start_flow(hass)

    assert set(result["data"]) == {CONF_NAME, CONF_RELAY_ENTITY, CONF_LAMP_ENTITIES}


async def test_multiple_lamps_are_stored(hass):
    result = await _start_flow(hass, lamps=[LAMP, LAMP2])

    assert result["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_LAMP_ENTITIES] == [LAMP, LAMP2]


async def test_ensure_light_on_can_be_disabled(hass):
    result = await _start_flow(hass, ensure_light_on=False)

    assert result["options"][CONF_ENSURE_LIGHT_ON] is False


async def test_show_and_advanced_settings_end_up_in_options(hass):
    result = await _start_flow(
        hass,
        show_lamps=True,
        show_relay=True,
        advanced={
            CONF_GESTURE_ENABLED: False,
            CONF_GESTURE_WINDOW: 4.0,
            CONF_DOUBLE_PRESS_FULL_BRIGHTNESS: False,
        },
    )

    assert result["options"][CONF_SHOW_LAMPS] is True
    assert result["options"][CONF_SHOW_RELAY] is True
    advanced = result["options"][CONF_ADVANCED]
    assert advanced[CONF_GESTURE_ENABLED] is False
    assert advanced[CONF_GESTURE_WINDOW] == 4.0
    assert advanced[CONF_DOUBLE_PRESS_FULL_BRIGHTNESS] is False


def _make_entry(hass, **data_overrides) -> MockConfigEntry:
    data = {
        CONF_NAME: "Test Light",
        CONF_RELAY_ENTITY: RELAY,
        CONF_LAMP_ENTITIES: [LAMP],
        **data_overrides,
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data=data,
        options={
            CONF_ADVANCED: {},
            CONF_SHOW_LAMPS: False,
            CONF_SHOW_RELAY: False,
            CONF_ENSURE_LIGHT_ON: True,
        },
        title="Test Light",
    )
    entry.add_to_hass(hass)
    return entry


async def test_options_flow_has_same_fields_as_initial_setup(hass):
    """SPEC-Anforderung: nachtraegliche Konfiguration == initiale Konfiguration."""
    entry = _make_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    initial_keys = {k.schema for k in result["data_schema"].schema}
    expected = {
        CONF_NAME,
        CONF_RELAY_ENTITY,
        CONF_LAMP_ENTITIES,
        CONF_ENSURE_LIGHT_ON,
        CONF_SHOW_LAMPS,
        CONF_SHOW_RELAY,
        CONF_ADVANCED,
    }
    assert initial_keys == expected


async def test_options_flow_same_entity_shows_error(hass):
    entry = _make_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _submission(relay=LAMP, lamps=[LAMP])
    )

    assert result["type"] == data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "same_entity"}


async def test_options_flow_updates_show_and_advanced(hass):
    entry = _make_entry(hass)
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "off")
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _submission(
            show_lamps=True,
            show_relay=True,
            ensure_light_on=False,
            advanced={CONF_GESTURE_ENABLED: False, CONF_GESTURE_WINDOW: 3.0},
        ),
    )

    assert result["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_SHOW_LAMPS] is True
    assert result["data"][CONF_SHOW_RELAY] is True
    assert result["data"][CONF_ENSURE_LIGHT_ON] is False
    assert result["data"][CONF_ADVANCED][CONF_GESTURE_ENABLED] is False
    assert entry.data[CONF_LAMP_ENTITIES] == [LAMP]


async def test_options_flow_swaps_lamp_without_touching_hardware(hass):
    """Lampentausch braucht keinen Zwischenschritt mehr -- nichts wird geprueft."""
    entry = _make_entry(hass)
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "off")
    hass.states.async_set(LAMP2, "off")
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _submission(lamps=[LAMP2])
    )

    assert result["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert entry.data[CONF_LAMP_ENTITIES] == [LAMP2]
    assert entry.title == "Test Light"
