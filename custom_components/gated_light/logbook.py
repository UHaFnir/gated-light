"""Logbuch-Eintraege fuer erkannte Pressen.

Setzt das Bus-Event `gated_light.press` in einen lesbaren Satz um. Weil das
Event die device_id traegt, landet der Eintrag in der Logbuch-Karte der
Geraeteseite (die filtert nach device_ids) -- ohne dass dafuer eine Entity
noetig waere. Muster: `homeassistant/components/shelly/logbook.py`.
"""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.logbook import LOGBOOK_ENTRY_MESSAGE, LOGBOOK_ENTRY_NAME
from homeassistant.core import Event, HomeAssistant, callback

from .const import (
    ATTR_EVENT_TYPE,
    DOMAIN,
    EVENT_GATED_LIGHT_PRESS,
    EVENT_TYPE_DOUBLE_PRESS,
    EVENT_TYPE_LONG_PRESS,
    EVENT_TYPE_PRESS,
    EVENT_TYPE_VIRTUAL_DOUBLE_PRESS,
    EVENT_TYPE_VIRTUAL_PRESS,
)

# Alltagssprache statt Fachbegriff -- dieselbe Linie wie im Config Flow
# ("Erkennung von 2x Ein-Schalten" statt "Power-On-Geste").
_MESSAGES = {
    EVENT_TYPE_PRESS: "wurde eingeschaltet",
    EVENT_TYPE_DOUBLE_PRESS: "wurde 2x hintereinander eingeschaltet",
    EVENT_TYPE_LONG_PRESS: "wurde lang gedrueckt",
    EVENT_TYPE_VIRTUAL_PRESS: "wurde ueber Home Assistant eingeschaltet",
    EVENT_TYPE_VIRTUAL_DOUBLE_PRESS: (
        "wurde ueber Home Assistant 2x hintereinander eingeschaltet"
    ),
}


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, str]]], None],
) -> None:
    """Describe logbook events."""

    @callback
    def async_describe_press_event(event: Event) -> dict[str, str]:
        event_type = event.data.get(ATTR_EVENT_TYPE, "")
        return {
            LOGBOOK_ENTRY_NAME: "Gated Light",
            LOGBOOK_ENTRY_MESSAGE: _MESSAGES.get(
                event_type, f"meldete ein unbekanntes Ereignis ({event_type})"
            ),
        }

    async_describe_event(DOMAIN, EVENT_GATED_LIGHT_PRESS, async_describe_press_event)
