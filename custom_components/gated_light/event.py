"""Event platform for Gated Light.

EventEntity fuer die Presse-Erkennung (SPEC.md Abschnitt 5, "Ausgaenge"):
zeitgestempelt, direkt als Automations-Trigger nutzbar.

Standardmaessig **ausgeblendet** (`entity_registry_visible_default = False`):
der uebliche Weg zur Presse fuehrt ueber die Geraete-Trigger (device_trigger.py)
und das Geraete-Logbuch (logbook.py), die beide ganz ohne Entity auskommen. Die
Entity bleibt nur als einzige Quelle eines *Zustands* (Zeitstempel der letzten
Presse) bestehen -- wer den braucht, kann sie in der Geraetesicht einblenden.
"""

from __future__ import annotations

from typing import ClassVar

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, GESTURE_EVENT_TYPES
from .coordinator import GatedLightCoordinator
from .device import build_device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Gated Light gesture event entity."""
    coordinator: GatedLightCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([GatedLightGestureEvent(coordinator, entry)])


class GatedLightGestureEvent(EventEntity):
    """Feuert bei einer erkannten Presse (SPEC.md Abschnitt 5)."""

    _attr_should_poll = False
    _attr_event_types: ClassVar[list[str]] = list(GESTURE_EVENT_TYPES)
    _attr_translation_key = "power_on_gesture"
    _attr_entity_registry_visible_default = False

    def __init__(self, coordinator: GatedLightCoordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_power_on_gesture"
        self._attr_device_info = build_device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Auf Gesten-Events des Coordinators reagieren."""
        self.async_on_remove(
            self._coordinator.async_add_gesture_listener(self._async_handle_gesture)
        )

    @callback
    def _async_handle_gesture(self, event_type: str) -> None:
        self._trigger_event(event_type)
        self.async_write_ha_state()
