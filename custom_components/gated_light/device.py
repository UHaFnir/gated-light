"""Gemeinsame Geraete-Identitaet fuer alle Entities eines Config Entry.

Ohne dieses gemeinsame DeviceInfo landen Light- und Event-Entity ungruppiert
nebeneinander statt unter einem Geraet (siehe Plan-Notiz "gemeinsames Geraet
fuer Licht- und Event-Entity").
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN


def build_device_info(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
    )


def async_ensure_device_id(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Legt das Geraet an (falls noetig) und gibt seine device_id zurueck.

    Wird beim Setup aufgerufen, bevor Plattformen geladen werden: die
    Presse-Events (`device_trigger.py`, `logbook.py`) haengen an der device_id,
    nicht an einer Entity, und muessen deshalb unabhaengig davon existieren, ob
    und wann eine Entity angelegt wird.
    """
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, **build_device_info(entry)
    )
    return device.id
