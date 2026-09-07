"""Diagnostics for Gated Light.

Gibt die Konfiguration eines Entry aus -- inklusive der Schalter, die das
Verhalten nach dem Einschalten steuern (SPEC.md Abschnitt 1). Der frueher hier
ausgegebene Probe-Report ist mit der Probe selbst entfallen.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_ADVANCED,
    CONF_BUTTON_EVENT_ENTITY,
    CONF_DOUBLE_PRESS_FULL_BRIGHTNESS,
    CONF_ENSURE_LIGHT_ON,
    CONF_GESTURE_ENABLED,
    CONF_GESTURE_WINDOW,
    CONF_LAMP_ENTITIES,
    CONF_RELAY_ENTITY,
    CONF_SHOW_LAMPS,
    CONF_SHOW_RELAY,
    DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS,
    DEFAULT_ENSURE_LIGHT_ON,
    DEFAULT_GESTURE_ENABLED,
    DEFAULT_GESTURE_WINDOW,
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Diagnostics fuer einen Config Entry."""
    advanced = entry.options.get(CONF_ADVANCED, {})
    return {
        "relay_entity_id": entry.data.get(CONF_RELAY_ENTITY),
        "lamp_entity_ids": entry.data.get(CONF_LAMP_ENTITIES),
        "ensure_light_on": entry.options.get(CONF_ENSURE_LIGHT_ON, DEFAULT_ENSURE_LIGHT_ON),
        "double_press_full_brightness": advanced.get(
            CONF_DOUBLE_PRESS_FULL_BRIGHTNESS, DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS
        ),
        "gesture_enabled": advanced.get(CONF_GESTURE_ENABLED, DEFAULT_GESTURE_ENABLED),
        "gesture_window": advanced.get(CONF_GESTURE_WINDOW, DEFAULT_GESTURE_WINDOW),
        "show_relay": entry.options.get(CONF_SHOW_RELAY, False),
        "show_lamps": entry.options.get(CONF_SHOW_LAMPS, False),
        "button_event_entity_id": advanced.get(CONF_BUTTON_EVENT_ENTITY),
    }
