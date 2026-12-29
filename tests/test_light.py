"""Integration-level tests for the Gated Light light entity."""

from __future__ import annotations

import pytest
from homeassistant.const import ATTR_GROUP_ENTITIES
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
    mock_restore_cache,
)

from custom_components.gated_light.const import (
    CONF_LAMP_ENTITIES,
    CONF_RELAY_ENTITY,
    CONF_SHOW_LAMPS,
    CONF_SHOW_RELAY,
    DEFAULT_AVAILABILITY_GRACE_PERIOD,
    DOMAIN,
)

RELAY = "switch.test_relay"
LAMP = "light.test_lamp"
LAMP2 = "light.test_lamp_2"


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def _setup_entry(hass, *, lamps: list[str] | None = None, options: dict | None = None) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={CONF_RELAY_ENTITY: RELAY, CONF_LAMP_ENTITIES: lamps or [LAMP]},
        options=options or {},
        title="Gated Light (test)",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _gated_light_entity_id(hass, entry: MockConfigEntry) -> str:
    """entity_id der kombinierten gated_light-Entity (unique_id == entry_id)."""
    ent_reg = er.async_get(hass)
    entity_id = ent_reg.async_get_entity_id("light", DOMAIN, entry.entry_id)
    assert entity_id is not None
    return entity_id


async def test_setup_creates_light_entity_mapping_relay_state(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    entity_id = _gated_light_entity_id(hass, entry)
    assert hass.states.get(entity_id).state == "off"


async def test_turn_on_without_params_forwards_to_relay(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)
    calls = async_mock_service(hass, "switch", "turn_on")

    entity_id = _gated_light_entity_id(hass, entry)
    await hass.services.async_call("light", "turn_on", {"entity_id": entity_id}, blocking=True)

    assert len(calls) == 1
    assert calls[0].data["entity_id"] == RELAY


async def test_turn_off_forwards_to_relay(hass):
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", {"brightness": 100})
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)
    calls = async_mock_service(hass, "switch", "turn_off")

    entity_id = _gated_light_entity_id(hass, entry)
    await hass.services.async_call("light", "turn_off", {"entity_id": entity_id}, blocking=True)

    assert len(calls) == 1
    assert calls[0].data["entity_id"] == RELAY


async def test_color_mode_falls_back_to_supported_mode_not_onoff(hass):
    """Regression: WiZ-Birnen liefern color_mode=None waehrend sie aus sind, aber
    supported_color_modes bleibt gesetzt. ONOFF als Fallback ist dann kein
    gueltiges Mitglied und HA lehnt den State-Write ab -- die Entity wird nie
    angelegt (siehe docs/NOTES.md: 'Error adding entity ... for domain light')."""
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(
        LAMP,
        "off",
        {
            "supported_color_modes": ["color_temp", "rgbw"],
            "color_mode": None,
        },
    )
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    # Lampe verschwindet kurz (z.B. WLAN-Reconnect) waehrend das Relais
    # eingeschaltet wird: optimistischer "on"-Zustand (SPEC.md Abschnitt 2)
    # nutzt dabei die zuletzt bekannten Attribute -- inklusive color_mode=None.
    hass.states.async_set(LAMP, "unavailable")
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()

    entity_id = _gated_light_entity_id(hass, entry)
    state = hass.states.get(entity_id)
    assert state.state == "on"
    assert state.attributes["color_mode"] in {"color_temp", "rgbw"}


async def test_lamp_attributes_pass_through_when_on(hass):
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(
        LAMP,
        "on",
        {
            "brightness": 150,
            "color_mode": "brightness",
            "supported_color_modes": ["brightness"],
        },
    )
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    entity_id = _gated_light_entity_id(hass, entry)
    state = hass.states.get(entity_id)
    assert state.state == "on"
    assert state.attributes["brightness"] == 150


async def test_main_entity_is_dimmable_not_switch_when_show_lamps_enabled(hass):
    """Regression: die fruehere Gruppen-Attribut-Loesung liess die Haupt-Entity
    faelschlich auf reinen Toggle (nur ONOFF) zurueckfallen, sobald irgendein
    Anzeige-Toggle aktiv war."""
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(
        LAMP,
        "on",
        {
            "brightness": 150,
            "color_mode": "brightness",
            "supported_color_modes": ["brightness"],
        },
    )
    await hass.async_block_till_done()

    entry = await _setup_entry(hass, options={CONF_SHOW_LAMPS: True, CONF_SHOW_RELAY: True})

    entity_id = _gated_light_entity_id(hass, entry)
    state = hass.states.get(entity_id)
    # Der Legacy-Weg (Mitglieder im `entity_id`-Attribut) bleibt bewusst
    # ungenutzt -- die Mitglieder gehen ueber `group_entities`, siehe unten.
    assert "entity_id" not in state.attributes
    assert state.attributes["supported_color_modes"] == ["brightness"]
    assert state.attributes["brightness"] == 150


# -- Mitgliederliste im Steuerungs-Dialog (SPEC.md Abschnitt 5b) ---------------


def _group_members(hass, entry: MockConfigEntry) -> list[str] | None:
    """Die Mitglieder, die das Frontend im Steuerungs-Dialog rendert.

    Frontend-Quelle ist `entry.capabilities.group_entities`
    (frontend/src/dialogs/more-info/more-info-content.ts), deshalb wird hier
    der Registry-Eintrag geprueft und nicht das State-Attribut.
    """
    ent_reg = er.async_get(hass)
    registry_entry = ent_reg.async_get(_gated_light_entity_id(hass, entry))
    return (registry_entry.capabilities or {}).get(ATTR_GROUP_ENTITIES)


async def test_no_group_members_by_default(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    assert _group_members(hass, entry) is None
    # Und weiterhin genau eine Light-Entity, keine Proxys.
    assert len(hass.states.async_entity_ids("light")) == 2  # gated_light + LAMP-Stub


async def test_show_options_list_real_entities_as_group_members(hass):
    hass.states.async_set(RELAY, "off", {"friendly_name": "Buero Relais"})
    hass.states.async_set(LAMP, "on", {"friendly_name": "Buero Birne"})
    hass.states.async_set(LAMP2, "off", {"friendly_name": "Buero Birne 2"})
    await hass.async_block_till_done()

    entry = await _setup_entry(
        hass,
        lamps=[LAMP, LAMP2],
        options={CONF_SHOW_LAMPS: True, CONF_SHOW_RELAY: True},
    )

    # Lampen zuerst, Relais als Gatter darunter -- und es sind die echten
    # Entities, keine Proxys.
    assert _group_members(hass, entry) == [LAMP, LAMP2, RELAY]
    assert len(hass.states.async_entity_ids("light")) == 3  # gated_light + 2 Stubs


async def test_show_relay_only_lists_relay(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "off")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass, options={CONF_SHOW_RELAY: True})

    assert _group_members(hass, entry) == [RELAY]


async def test_turn_on_reaches_own_entity_despite_group_members(hass):
    """Regression: die Mitgliederliste darf die Entity nicht aufloesen.

    `helpers/group.py::expand_entity_ids` ersetzt GenericGroup-Entities bei
    jedem Entity-Service-Call durch ihre Mitglieder -- `light.turn_on` ginge
    dann direkt an Relais und Lampe und der Relais-vor-Lampe-Ablauf waere
    umgangen. Deshalb nutzt member_group.py eine eigene `Group`-Subklasse. Der Test
    haelt das fest: nur wenn unsere Entity den Aufruf selbst bekommt, setzt der
    Coordinator den Relais-Befehl ab.
    """
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(
        hass, options={CONF_SHOW_LAMPS: True, CONF_SHOW_RELAY: True}
    )
    relay_calls = async_mock_service(hass, "switch", "turn_on")

    # Bewusst ueber den echten light.turn_on-Service, nicht am Entity-Objekt:
    # nur so laeuft die Target-Aufloesung inkl. Gruppen-Expansion mit.
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": _gated_light_entity_id(hass, entry)}, blocking=True
    )

    assert len(relay_calls) == 1
    assert relay_calls[0].data["entity_id"] == RELAY


async def test_light_and_event_entity_share_one_device(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)
    ent_reg = er.async_get(hass)

    light_entry = ent_reg.async_get(_gated_light_entity_id(hass, entry))
    event_entity_id = hass.states.async_entity_ids("event")[0]
    event_entry = ent_reg.async_get(event_entity_id)

    assert light_entry.device_id is not None
    assert light_entry.device_id == event_entry.device_id


# -- „Immer dieselbe Entity" (SPEC.md Abschnitt 2) -----------------------------


async def test_entity_stays_available_when_lamp_is_permanently_gone(hass):
    """Eine stromlose/abgemeldete Lampe darf die Entity nicht verschwinden lassen.

    Sonst bleibt am Ende nur das nackte Relais zum Bedienen uebrig -- genau das,
    was diese Integration verhindern soll.
    """
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    # Grace-Period simulieren, ohne echte Zeit verstreichen zu lassen.
    coordinator._relay_on_since = hass.loop.time() - DEFAULT_AVAILABILITY_GRACE_PERIOD - 1
    coordinator._async_update_listeners()
    await hass.async_block_till_done()

    assert coordinator.lamp_permanently_unavailable is True
    state = hass.states.get(_gated_light_entity_id(hass, entry))
    assert state.state == "on"


async def test_capabilities_survive_restart_with_unavailable_lamp(hass):
    """Nach einem Neustart bleibt der Dimmer ein Dimmer.

    Ist die Lampe beim Start stromlos, kennt der Coordinator ihre Faehigkeiten
    nicht -- ohne RestoreEntity faellt die Entity dann auf ONOFF zurueck und
    das Frontend zeigt nur noch einen Schalter.
    """
    mock_restore_cache(
        hass,
        (
            State(
                "light.gated_light_test",
                "off",
                {
                    "supported_color_modes": ["color_temp", "rgbw"],
                    "min_color_temp_kelvin": 2200,
                    "max_color_temp_kelvin": 6500,
                    "effect_list": ["Cozy"],
                    "supported_features": 4,
                },
            ),
        ),
    )
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    state = hass.states.get(_gated_light_entity_id(hass, entry))
    assert set(state.attributes["supported_color_modes"]) == {"color_temp", "rgbw"}
    assert state.attributes["min_color_temp_kelvin"] == 2200
    assert state.attributes["effect_list"] == ["Cozy"]
    assert state.attributes["supported_features"] == 4


async def test_live_lamp_attributes_win_over_restored_ones(hass):
    """Der wiederhergestellte Stand ist nur Fallback, nie die Wahrheit."""
    mock_restore_cache(
        hass,
        (State("light.gated_light_test", "off", {"supported_color_modes": ["onoff"]}),),
    )
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(
        LAMP, "on", {"supported_color_modes": ["brightness"], "brightness": 200}
    )
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    state = hass.states.get(_gated_light_entity_id(hass, entry))
    assert state.attributes["supported_color_modes"] == ["brightness"]
    assert state.attributes["brightness"] == 200


# -- „Immer ein dimmbares Licht" (SPEC.md Abschnitt 2) -------------------------
#
# Die drei Faelle, in denen die Entity frueher als reiner Schalter erschien.
# Vorlage ist der echte Testlauf: WiZ-Birne hinter einem Shelly-Relais,
# Relais aus -> Lampe stromlos -> `unavailable`.

_WIZ_CAPABILITIES = {
    "supported_color_modes": ["color_temp", "rgbw"],
    "min_color_temp_kelvin": 2200,
    "max_color_temp_kelvin": 6500,
    "effect_list": ["Cozy", "Ocean"],
}


async def test_dimmable_when_lamp_state_is_unavailable_but_carries_capabilities(hass):
    """Der Live-Fall: HA laesst die Faehigkeiten am unavailable-State stehen.

    Genau diese Attribute wurden frueher verworfen -- Ergebnis war ONOFF, also
    ein Schalter statt eines Dimmers.
    """
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable", {**_WIZ_CAPABILITIES, "supported_features": 4})
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    state = hass.states.get(_gated_light_entity_id(hass, entry))
    assert set(state.attributes["supported_color_modes"]) == {"color_temp", "rgbw"}
    assert state.attributes["min_color_temp_kelvin"] == 2200
    assert state.attributes["effect_list"] == ["Cozy", "Ocean"]
    assert state.attributes["supported_features"] == 4


async def test_dimmable_from_lamp_registry_when_lamp_has_no_state_at_all(hass):
    """Haerteste Variante: die Lampe hat (noch) gar keinen State.

    Passiert, wenn die besitzende Integration beim Start noch nicht geladen ist.
    Der Entity-Registry-Eintrag der Lampe haelt die Faehigkeiten trotzdem.
    """
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create(
        "light",
        "wiz",
        "wiz-unique-id",
        suggested_object_id="test_lamp",
        capabilities=_WIZ_CAPABILITIES,
        supported_features=4,
    )
    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    state = hass.states.get(_gated_light_entity_id(hass, entry))
    assert set(state.attributes["supported_color_modes"]) == {"color_temp", "rgbw"}
    assert state.attributes["supported_features"] == 4


async def test_own_registry_entry_reports_real_color_modes(hass):
    """Was das Frontend als Fallback liest, muss dasselbe sagen wie der State."""
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable", _WIZ_CAPABILITIES)
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    ent_reg = er.async_get(hass)
    own_entry = ent_reg.async_get(_gated_light_entity_id(hass, entry))
    assert set(own_entry.capabilities["supported_color_modes"]) == {"color_temp", "rgbw"}


async def test_onoff_only_when_nothing_knows_better(hass):
    """Kein Raten in die andere Richtung: ohne jede Quelle bleibt es ONOFF."""
    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)

    state = hass.states.get(_gated_light_entity_id(hass, entry))
    assert state.attributes["supported_color_modes"] == ["onoff"]


# -- Effekt endet, sobald die Lampe keinen mehr meldet -------------------------


async def test_effect_clears_when_lamp_reports_none(hass):
    """Regression: nach Effekt -> Farbe blieb der alte Effekt stehen."""
    caps = {**_WIZ_CAPABILITIES, "supported_features": 4}
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", {**caps, "color_mode": "rgbw", "effect": "Cozy"})
    await hass.async_block_till_done()

    entry = await _setup_entry(hass)
    entity_id = _gated_light_entity_id(hass, entry)
    assert hass.states.get(entity_id).attributes["effect"] == "Cozy"

    # Zweites Event mit Effekt, damit er sicher auch im Cache liegt.
    hass.states.async_set(LAMP, "on", {**caps, "color_mode": "rgbw", "effect": "Ocean"})
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).attributes["effect"] == "Ocean"

    hass.states.async_set(
        LAMP,
        "on",
        {**caps, "color_mode": "rgbw", "rgbw_color": (255, 0, 0, 0), "effect": None},
    )
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state.attributes["effect"] is None
    assert state.attributes["effect_list"] == ["Cozy", "Ocean"]

    # Lampe weg, Relais an: der alte Effekt darf nicht aus dem Cache auftauchen.
    hass.states.async_set(LAMP, "unavailable", caps)
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state.state == "on"
    assert state.attributes["effect"] is None
    assert state.attributes["effect_list"] == ["Cozy", "Ocean"]


async def test_running_effect_survives_unavailable_lamp(hass):
    """Der Rueckfall auf den letzten Effekt bleibt fuer eine fehlende Lampe."""
    caps = {**_WIZ_CAPABILITIES, "supported_features": 4}
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", caps)
    await hass.async_block_till_done()
    entry = await _setup_entry(hass)

    hass.states.async_set(LAMP, "on", {**caps, "color_mode": "rgbw", "effect": "Cozy"})
    await hass.async_block_till_done()
    hass.states.async_set(LAMP, "unavailable", caps)
    await hass.async_block_till_done()

    state = hass.states.get(_gated_light_entity_id(hass, entry))
    assert state.attributes["effect"] == "Cozy"
