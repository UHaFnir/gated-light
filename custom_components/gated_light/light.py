"""Light platform for Gated Light.

LightEntity-Wrapper: Relais + Lampe(n) -> eine Entity. Siehe SPEC.md Abschnitt 2
(Verhaltensmodell) und Phase 1. Optional (CONF_SHOW_LAMPS / CONF_SHOW_RELAY)
meldet die Entity die echten Lampen bzw. das echte Relais als Gruppenmitglieder,
die das Frontend im Steuerungs-Dialog unter dem Dimmer anzeigt -- ohne dafuer
zusaetzliche Entities anzulegen (siehe member_group.py).

Die Entity ist die *einzige* sichtbare Entity des Geraets und bleibt deshalb
bewusst immer dieselbe: sie wird nicht unavailable, nur weil die Lampe stromlos
ist, und behaelt ihre Faehigkeiten (Dimmer, Farbe, Effekte) ueber Neustarts
hinweg -- die zuletzt bekannten Lampen-Attribute kommen per RestoreEntity
zurueck in den Coordinator.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import LightEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_GROUP_ENTITIES
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_SHOW_LAMPS, CONF_SHOW_RELAY, DOMAIN
from .coordinator import GatedLightCoordinator
from .device import build_device_info
from .light_passthrough import ColorPassthroughMixin
from .member_group import MemberGroup


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Gated Light entity."""
    coordinator: GatedLightCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([GatedLightEntity(coordinator, entry)])


def _member_entity_ids(entry: ConfigEntry, coordinator: GatedLightCoordinator) -> list[str]:
    """Die im Steuerungs-Dialog gezeigten Mitglieder, in Anzeige-Reihenfolge.

    Lampen zuerst, Relais darunter: die Lampen sind das, was man anfasst, das
    Relais ist das Gatter dahinter.

    Voraussetzung fuer jedes Mitglied: es darf im Entity-Registry nicht
    versteckt sein (`hidden_by`), sonst filtert das Frontend es aus der Liste --
    siehe docs/NOTES.md, "Versteckte Mitglieder".
    """
    members: list[str] = []
    if entry.options.get(CONF_SHOW_LAMPS, False):
        members.extend(coordinator.lamp_entity_ids)
    if entry.options.get(CONF_SHOW_RELAY, False):
        members.append(coordinator.relay_entity_id)
    return members


class GatedLightEntity(ColorPassthroughMixin, LightEntity, RestoreEntity):
    """Fasst Relais und Lampe(n) zu einer Light-Entity zusammen (SPEC.md Abschnitt 2)."""

    _attr_should_poll = False
    # Die Mitgliederliste ist ueber die Lebensdauer des Entry konstant --
    # Aufzeichnen waere reine Datenbank-Last (wie bei HA's GroupEntity).
    _unrecorded_attributes = frozenset({ATTR_GROUP_ENTITIES})

    def __init__(self, coordinator: GatedLightCoordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = entry.entry_id
        self._attr_name = entry.title
        self._attr_device_info = build_device_info(entry)
        if members := _member_entity_ids(entry, coordinator):
            # Muss vor async_internal_added_to_hass stehen, dort wird `group`
            # einmalig eingelesen. Optionsaenderungen laden den Entry neu, die
            # Liste kann also nicht veralten.
            self.group = MemberGroup(self, members)

    async def async_added_to_hass(self) -> None:
        """Zuletzt bekannte Faehigkeiten zurueckholen, auf Coordinator horchen."""
        await super().async_added_to_hass()

        # Ohne das faellt die Entity nach einem HA-Neustart auf ONOFF zurueck,
        # solange die Lampe stromlos (= unavailable) ist -- aus dem Dimmer
        # wuerde ein blosser Schalter. Die Faehigkeits-Attribute
        # (supported_color_modes, min/max Kelvin, effect_list) stehen auch dann
        # im gespeicherten Zustand, wenn die Entity beim Beenden nichts von der
        # Lampe wusste, weil HA Capability-Attribute unabhaengig vom
        # Zustandswert schreibt.
        if (last_state := await self.async_get_last_state()) is not None:
            self._coordinator.async_restore_lamp_attrs(last_state.attributes)

        self.async_on_remove(self._coordinator.async_add_listener(self.async_write_ha_state))

    def _get_attr(self, name: str) -> Any:
        return self._coordinator.get_attribute(name)

    @property
    def available(self) -> bool:
        """Nur das Relais entscheidet ueber die Verfuegbarkeit.

        Eine fehlende Lampe (stromlos, WLAN weg) macht die kombinierte Entity
        ausdruecklich *nicht* unavailable: sie ist die einzige sichtbare Entity
        des Geraets, und ein Verschwinden wuerde genau den Zustand erzeugen, den
        dieses Projekt vermeiden will -- Bedienung nur noch ueber das nackte
        Relais (SPEC.md Abschnitt 2). Das Diagnose-Signal dafuer bleibt
        `coordinator.lamp_permanently_unavailable`.
        """
        return self._coordinator.available

    @property
    def is_on(self) -> bool | None:
        return self._coordinator.is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._coordinator.async_turn_on(**kwargs)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._coordinator.async_turn_off()
