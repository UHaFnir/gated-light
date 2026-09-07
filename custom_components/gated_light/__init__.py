"""The Gated Light integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import HomeAssistant, callback

from .const import (
    ATTR_EVENT_TYPE,
    CONF_ADVANCED,
    CONF_BUTTON_EVENT_ENTITY,
    CONF_DOUBLE_PRESS_FULL_BRIGHTNESS,
    CONF_ENSURE_LIGHT_ON,
    CONF_GESTURE_ENABLED,
    CONF_GESTURE_WINDOW,
    CONF_LAMP_ENTITIES,
    CONF_RELAY_ENTITY,
    DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS,
    DEFAULT_ENSURE_LIGHT_ON,
    DEFAULT_GESTURE_ENABLED,
    DEFAULT_GESTURE_WINDOW,
    DOMAIN,
    EVENT_GATED_LIGHT_PRESS,
    PLATFORMS,
)
from .coordinator import GatedLightCoordinator
from .device import async_ensure_device_id

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Gated Light from a config entry."""
    advanced = entry.options.get(CONF_ADVANCED, {})
    coordinator = GatedLightCoordinator(
        hass,
        entry.data[CONF_RELAY_ENTITY],
        entry.data[CONF_LAMP_ENTITIES],
        gesture_enabled=advanced.get(CONF_GESTURE_ENABLED, DEFAULT_GESTURE_ENABLED),
        gesture_window=advanced.get(CONF_GESTURE_WINDOW, DEFAULT_GESTURE_WINDOW),
        button_event_entity_id=advanced.get(CONF_BUTTON_EVENT_ENTITY),
        ensure_light_on=entry.options.get(CONF_ENSURE_LIGHT_ON, DEFAULT_ENSURE_LIGHT_ON),
        double_press_full_brightness=advanced.get(
            CONF_DOUBLE_PRESS_FULL_BRIGHTNESS, DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS
        ),
    )
    coordinator.async_setup()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    # Geraet vor den Plattformen anlegen: die Presse-Events haengen an der
    # device_id, nicht an einer Entity (device_trigger.py, logbook.py).
    device_id = async_ensure_device_id(hass, entry)

    @callback
    def _async_fire_press_event(event_type: str) -> None:
        hass.bus.async_fire(
            EVENT_GATED_LIGHT_PRESS,
            {ATTR_DEVICE_ID: device_id, ATTR_EVENT_TYPE: event_type},
        )

    entry.async_on_unload(coordinator.async_add_gesture_listener(_async_fire_press_event))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Optionen (Presse-/Anzeige-Einstellungen) wurden geaendert -> Entry neu laden."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: GatedLightCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        coordinator.async_unload()
    return unload_ok


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Alte Entries auf das aktuelle Schema heben.

    v1 -> v2: Einzel-Lampe wird Liste, Zaehlstufen-Option faellt weg.
    v2 -> v3: die Probe ist ersatzlos entfallen (SPEC.md Abschnitt 1) --
    `probe_result` und `power_on_mode` sind tote Schluessel und fliegen raus.
    Was die Probe frueher in eine Lampe geschrieben hat, bleibt dort stehen: wir
    kennen den vorherigen Wert nicht und raten ihn nicht.
    """
    if entry.version == 1:
        data = dict(entry.data)
        old_lamp_entity_id = data.pop("lamp_entity_id", None)
        if old_lamp_entity_id is not None:
            data[CONF_LAMP_ENTITIES] = [old_lamp_entity_id]

        options = dict(entry.options)
        options.pop("gesture_max_count", None)
        advanced = {
            CONF_GESTURE_ENABLED: options.pop(CONF_GESTURE_ENABLED, DEFAULT_GESTURE_ENABLED),
            CONF_GESTURE_WINDOW: options.pop(CONF_GESTURE_WINDOW, DEFAULT_GESTURE_WINDOW),
        }
        options[CONF_ADVANCED] = advanced

        hass.config_entries.async_update_entry(entry, data=data, options=options, version=2)
        _LOGGER.debug("Gated Light Entry %s auf Version 2 migriert", entry.entry_id)

    if entry.version == 2:
        data = dict(entry.data)
        data.pop("probe_result", None)
        data.pop("power_on_mode", None)

        hass.config_entries.async_update_entry(entry, data=data, version=3)
        _LOGGER.debug("Gated Light Entry %s auf Version 3 migriert", entry.entry_id)

    return True
