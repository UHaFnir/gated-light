"""Tests fuer die Logbuch-Beschreibung der Presse-Events."""

from __future__ import annotations

from homeassistant.components.logbook import LOGBOOK_ENTRY_MESSAGE, LOGBOOK_ENTRY_NAME
from homeassistant.core import Event

from custom_components.gated_light.const import (
    ATTR_EVENT_TYPE,
    DOMAIN,
    EVENT_GATED_LIGHT_PRESS,
    EVENT_TYPE_DOUBLE_PRESS,
    GESTURE_EVENT_TYPES,
)
from custom_components.gated_light.logbook import async_describe_events


def _describer(hass):
    """Holt den registrierten Describer, wie es die Logbuch-Komponente tut."""
    registered: dict[str, object] = {}

    def _collect(domain, event_type, describe_callback):
        assert domain == DOMAIN
        registered[event_type] = describe_callback

    async_describe_events(hass, _collect)
    assert set(registered) == {EVENT_GATED_LIGHT_PRESS}
    return registered[EVENT_GATED_LIGHT_PRESS]


async def test_double_press_gets_plain_language_message(hass):
    describe = _describer(hass)

    entry = describe(
        Event(EVENT_GATED_LIGHT_PRESS, {ATTR_EVENT_TYPE: EVENT_TYPE_DOUBLE_PRESS})
    )

    assert entry[LOGBOOK_ENTRY_NAME] == "Gated Light"
    assert entry[LOGBOOK_ENTRY_MESSAGE] == "wurde 2x hintereinander eingeschaltet"


async def test_every_press_type_has_a_message(hass):
    describe = _describer(hass)

    for event_type in GESTURE_EVENT_TYPES:
        message = describe(
            Event(EVENT_GATED_LIGHT_PRESS, {ATTR_EVENT_TYPE: event_type})
        )[LOGBOOK_ENTRY_MESSAGE]
        assert "unbekanntes Ereignis" not in message


async def test_unknown_press_type_does_not_crash(hass):
    describe = _describer(hass)

    message = describe(Event(EVENT_GATED_LIGHT_PRESS, {ATTR_EVENT_TYPE: "quintuple"}))[
        LOGBOOK_ENTRY_MESSAGE
    ]

    assert "quintuple" in message
