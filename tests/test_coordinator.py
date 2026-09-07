"""Tests for GatedLightCoordinator (SPEC.md Abschnitt 2, 4 und 5)."""

from __future__ import annotations

import asyncio

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.gated_light.const import (
    DEFAULT_AVAILABILITY_GRACE_PERIOD,
    EVENT_TYPE_DOUBLE_PRESS,
    EVENT_TYPE_LONG_PRESS,
    EVENT_TYPE_PRESS,
    EVENT_TYPE_VIRTUAL_DOUBLE_PRESS,
    FULL_BRIGHTNESS,
)
from custom_components.gated_light.coordinator import GatedLightCoordinator
from custom_components.gated_light.profiles import Profile

RELAY = "switch.test_relay"
LAMP = "light.test_lamp"
LAMP2 = "light.test_lamp_2"
BUTTON_EVENT_ENTITY = "event.test_button"


@pytest.fixture
async def coordinator(hass):
    """Coordinator ohne Nachlauf.

    `ensure_light_on=False`, damit die Tests zur Zustandsabbildung und zu den
    Befehlen nicht bei jeder Relais-Flanke den Hintergrund-Task mitbekommen.
    Der Nachlauf hat seinen eigenen Abschnitt weiter unten.
    """
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP], ensure_light_on=False)
    coord.async_setup()
    yield coord
    coord.async_unload()


async def test_off_maps_to_off(hass, coordinator):
    assert coordinator.is_on is False
    assert coordinator.available is True


async def test_relay_unavailable_maps_to_unavailable(hass, coordinator):
    hass.states.async_set(RELAY, "unavailable")
    await hass.async_block_till_done()

    assert coordinator.is_on is None
    assert coordinator.available is False


async def test_optimistic_on_within_grace_period(hass, coordinator):
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()

    # Lampe ist weiterhin "unavailable", aber noch innerhalb der Grace-Period.
    assert coordinator.is_on is True
    assert coordinator.lamp_permanently_unavailable is False


async def test_lamp_permanently_unavailable_after_grace_period(hass, coordinator):
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()

    # Grace-Period simulieren, ohne echte Zeit verstreichen zu lassen.
    coordinator._relay_on_since = hass.loop.time() - DEFAULT_AVAILABILITY_GRACE_PERIOD - 1

    assert coordinator.lamp_permanently_unavailable is True


async def test_relay_on_lamp_available_and_off_maps_to_off(hass, coordinator):
    """Zielbild: Relais an + Lampe verfuegbar -> die Lampe entscheidet (Nachtrag)."""
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await hass.async_block_till_done()

    assert coordinator.is_on is False
    assert coordinator.available is True


async def test_relay_on_lamp_available_and_on_maps_to_on(hass, coordinator):
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", {"brightness": 100})
    await hass.async_block_till_done()

    assert coordinator.is_on is True


async def test_lamp_attrs_cached_when_lamp_goes_unavailable(hass, coordinator):
    hass.states.async_set(
        LAMP,
        "on",
        {
            "brightness": 128,
            "color_mode": "brightness",
            "supported_color_modes": ["brightness"],
        },
    )
    await hass.async_block_till_done()
    assert coordinator.get_attribute("brightness") == 128

    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    # Fallback auf den zuletzt bekannten Wert statt ONOFF (SPEC.md Abschnitt 2).
    assert coordinator.get_attribute("brightness") == 128
    assert coordinator.get_attribute("supported_color_modes") == ["brightness"]


async def test_turn_off_switches_off_relay_only(hass, coordinator):
    calls = async_mock_service(hass, "switch", "turn_off")
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()

    await coordinator.async_turn_off()

    assert len(calls) == 1
    assert calls[0].data["entity_id"] == RELAY


async def test_turn_on_without_params_only_switches_relay(hass, coordinator):
    calls = async_mock_service(hass, "switch", "turn_on")

    await coordinator.async_turn_on()

    assert len(calls) == 1
    assert calls[0].data["entity_id"] == RELAY


async def test_turn_on_without_params_is_noop_if_already_on_and_lamp_on(hass, coordinator):
    calls = async_mock_service(hass, "switch", "turn_on")
    lamp_calls = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", {"brightness": 100})
    await hass.async_block_till_done()

    await coordinator.async_turn_on()

    assert len(calls) == 0
    assert len(lamp_calls) == 0


async def test_turn_on_without_params_while_relay_on_but_lamp_off_turns_on_lamp(hass, coordinator):
    """Nachtrag: Toggle bei Relais an + Lampe verfuegbar aber aus -> Lampe einschalten."""
    relay_calls = async_mock_service(hass, "switch", "turn_on")
    lamp_calls = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await hass.async_block_till_done()

    await coordinator.async_turn_on()

    assert len(relay_calls) == 0
    assert len(lamp_calls) == 1
    assert lamp_calls[0].data["entity_id"] == [LAMP]


async def test_turn_on_while_already_on_forwards_directly_to_lamp(hass, coordinator):
    relay_calls = async_mock_service(hass, "switch", "turn_on")
    lamp_calls = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()

    await coordinator.async_turn_on(brightness=200)

    assert len(relay_calls) == 0
    assert len(lamp_calls) == 1
    assert lamp_calls[0].data["entity_id"] == [LAMP]
    assert lamp_calls[0].data["brightness"] == 200


async def test_turn_on_with_params_while_off_uses_queue_path(hass, coordinator):
    relay_calls = async_mock_service(hass, "switch", "turn_on")
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    async def _make_lamp_available_soon() -> None:
        await asyncio.sleep(0)
        hass.states.async_set(LAMP, "on", {"brightness": 1})
        await hass.async_block_till_done()

    task = hass.async_create_task(_make_lamp_available_soon())
    await coordinator.async_turn_on(brightness=200)
    await task

    assert len(relay_calls) == 1
    assert relay_calls[0].data["entity_id"] == RELAY
    assert len(lamp_calls) == 1
    assert lamp_calls[0].data["entity_id"] == [LAMP]
    assert lamp_calls[0].data["brightness"] == 200


async def test_turn_on_with_params_while_off_still_forwards_after_timeout(
    hass, coordinator, monkeypatch
):
    """Fixer Timeout aus Phase 1: Parameter werden auch bei ausbleibender Lampe gesetzt."""
    import custom_components.gated_light.coordinator as coordinator_module

    monkeypatch.setattr(coordinator_module, "DEFAULT_AVAILABILITY_GRACE_PERIOD", 0.01)
    async_mock_service(hass, "switch", "turn_on")
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await coordinator.async_turn_on(brightness=50)

    assert len(lamp_calls) == 1
    assert lamp_calls[0].data["brightness"] == 50


async def test_turn_on_without_params_while_off_returns_before_lamp_appears(hass, coordinator):
    """Parameterlos: Relais an, fertig -- der Service-Call wartet nicht auf den Boot.

    Frueher hing das an der Probe (`power_on_behavior_known`); jetzt gilt es
    immer, weil der Nachlauf auf der Relais-Flanke im Hintergrund laeuft.
    """
    relay_calls = async_mock_service(hass, "switch", "turn_on")
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await coordinator.async_turn_on()

    assert len(relay_calls) == 1
    assert len(lamp_calls) == 0


# -- Mehrfach-Lampen ----------------------------------------------------------


async def test_turn_on_forwards_to_all_configured_lamps(hass):
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", {"brightness": 100})
    hass.states.async_set(LAMP2, "on", {"brightness": 100})
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP, LAMP2])
    coord.async_setup()
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await coord.async_turn_on(brightness=42)

    assert len(lamp_calls) == 1
    assert lamp_calls[0].data["entity_id"] == [LAMP, LAMP2]
    assert lamp_calls[0].data["brightness"] == 42
    coord.async_unload()


async def test_attributes_come_from_primary_lamp(hass):
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", {"brightness": 11})
    hass.states.async_set(LAMP2, "on", {"brightness": 99})
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP, LAMP2])
    coord.async_setup()

    assert coord.get_attribute("brightness") == 11
    coord.async_unload()


# -- Zyklus-Schutz (SPEC.md Abschnitt 4) -------------------------------------


async def test_cycle_protection_delays_turn_on_after_own_off(hass, coordinator):
    async_mock_service(hass, "switch", "turn_off")
    relay_on_calls = async_mock_service(hass, "switch", "turn_on")
    coordinator._profile = Profile(min_off_seconds=0.05, reset_threshold=3)

    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()
    await coordinator.async_turn_off()
    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()

    start = hass.loop.time()
    await coordinator.async_turn_on()
    elapsed = hass.loop.time() - start

    assert elapsed >= 0.04
    assert len(relay_on_calls) == 1


async def test_cycle_protection_no_delay_without_prior_own_off(hass, coordinator):
    relay_on_calls = async_mock_service(hass, "switch", "turn_on")
    coordinator._profile = Profile(min_off_seconds=5, reset_threshold=3)

    start = hass.loop.time()
    await coordinator.async_turn_on()
    elapsed = hass.loop.time() - start

    assert elapsed < 0.5
    assert len(relay_on_calls) == 1


# -- Nachlauf nach dem Einschalten (SPEC.md Abschnitt 1) ---------------------


@pytest.fixture
async def powerup_coordinator(hass):
    """Coordinator mit aktivem Nachlauf und kurzem Gestenfenster."""
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP], gesture_window=0.05)
    coord.async_setup()
    yield coord
    coord.async_unload()


async def _await_followup(hass, coord) -> None:
    """Wartet den Nachlauf-Task ab.

    Noetig, weil er als Hintergrund-Task laeuft und `async_block_till_done`
    solche Tasks bewusst nicht abwartet.
    """
    await hass.async_block_till_done()
    task = coord._powerup_task
    if task is not None:
        await task
    await hass.async_block_till_done()


async def _external_relay_on(hass) -> None:
    """off->on am Relais, ausgeloest von aussen (Netzschalter/Automation)."""
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()


async def test_lamp_that_comes_up_on_is_left_alone(hass, powerup_coordinator):
    """Kernregel (SPEC.md Abschnitt 1): konfiguriertes Startverhalten gilt.

    Kommt die Lampe von selbst an hoch, hat sie ein Power-On-Verhalten, das der
    Nutzer so wollte -- daran fasst die Integration nichts an. Weder ein
    zusaetzliches turn_on noch eine Helligkeitskorrektur.
    """
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await _external_relay_on(hass)
    assert powerup_coordinator._powerup_task is not None, "Nachlauf wurde nie gestartet"
    hass.states.async_set(LAMP, "on", {"brightness": 40})
    await _await_followup(hass, powerup_coordinator)

    assert lamp_calls == []


async def test_lamp_that_stays_off_is_switched_on_without_parameters(hass, powerup_coordinator):
    """Die eine Luecke: jemand schaltet ein und es bleibt dunkel."""
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await _external_relay_on(hass)
    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await _await_followup(hass, powerup_coordinator)

    assert len(lamp_calls) == 1
    assert lamp_calls[0].data["entity_id"] == [LAMP]
    # Ohne Parameter -- ueber Helligkeit und Farbe entscheidet die Birne.
    assert set(lamp_calls[0].data) == {"entity_id"}


async def test_followup_disabled_never_touches_the_lamp(hass, coordinator):
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await _external_relay_on(hass)
    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await _await_followup(hass, coordinator)

    assert lamp_calls == []


async def test_followup_stops_when_relay_goes_off_again(hass, powerup_coordinator):
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await _external_relay_on(hass)
    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()
    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await _await_followup(hass, powerup_coordinator)

    assert lamp_calls == []


async def test_followup_falls_back_to_current_state_after_timeout(hass, monkeypatch):
    """Kein State-Change nach dem Boot (z.B. Z2M haelt den alten Zustand).

    Dann bleibt nur der vorliegende Zustand -- ist die Lampe darin aus, wird sie
    nach Ablauf der Grace-Period trotzdem eingeschaltet.
    """
    import custom_components.gated_light.coordinator as coordinator_module

    monkeypatch.setattr(coordinator_module, "DEFAULT_AVAILABILITY_GRACE_PERIOD", 0.01)
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP])
    coord.async_setup()
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await _external_relay_on(hass)
    await _await_followup(hass, coord)

    assert len(lamp_calls) == 1
    coord.async_unload()


async def test_followup_gives_up_when_lamp_never_appears(hass, monkeypatch):
    import custom_components.gated_light.coordinator as coordinator_module

    monkeypatch.setattr(coordinator_module, "DEFAULT_AVAILABILITY_GRACE_PERIOD", 0.01)
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP])
    coord.async_setup()
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await _external_relay_on(hass)
    await _await_followup(hass, coord)

    assert lamp_calls == []
    coord.async_unload()


async def test_double_press_goes_to_full_brightness(hass, powerup_coordinator):
    """2x Ein-Schalten ist eine bewusste Geste -- volle Helligkeit, egal wie die
    Lampe hochgekommen ist."""
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await _external_relay_on(hass)
    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()
    await _external_relay_on(hass)
    hass.states.async_set(LAMP, "on", {"brightness": 10})
    await asyncio.sleep(0.1)
    await _await_followup(hass, powerup_coordinator)

    assert len(lamp_calls) == 1
    assert lamp_calls[0].data["brightness"] == FULL_BRIGHTNESS


async def test_double_press_without_full_brightness_behaves_like_single(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(
        hass, RELAY, [LAMP], gesture_window=0.05, double_press_full_brightness=False
    )
    coord.async_setup()
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    await _external_relay_on(hass)
    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()
    await _external_relay_on(hass)
    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await asyncio.sleep(0.1)
    await _await_followup(hass, coord)

    assert len(lamp_calls) == 1
    assert set(lamp_calls[0].data) == {"entity_id"}
    coord.async_unload()


async def test_virtual_double_press_does_not_change_brightness(hass):
    """Ein Doppeltipp im Dashboard ist keine Geste am Netzschalter."""
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", {"brightness": 10})
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP], gesture_window=0.05)
    coord.async_setup()
    events: list[str] = []
    coord.async_add_gesture_listener(events.append)
    lamp_calls = async_mock_service(hass, "light", "turn_on")

    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await hass.async_block_till_done()
    await coord.async_turn_on()
    await coord.async_turn_on()
    await asyncio.sleep(0.1)
    await _await_followup(hass, coord)

    # Die Geste wurde erkannt -- sie loest nur eben keine Helligkeitsaktion aus.
    assert events == [EVENT_TYPE_VIRTUAL_DOUBLE_PRESS]
    assert lamp_calls, "kein turn_on -- der Test wuerde sonst nichts pruefen"
    assert all("brightness" not in call.data for call in lamp_calls)
    coord.async_unload()


# -- Presse-Erkennung (SPEC.md Abschnitt 5) ----------------------------------


@pytest.fixture
async def gesture_coordinator(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(
        hass, RELAY, [LAMP], gesture_window=0.05, ensure_light_on=False
    )
    coord.async_setup()
    yield coord
    coord.async_unload()


async def _toggle_relay_externally(hass) -> None:
    """Simuliert eine off->on-Flanke, die nicht vom Coordinator ausgeloest wurde."""
    hass.states.async_set(RELAY, "off")
    await hass.async_block_till_done()
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()


async def test_double_press_fires_event(hass, gesture_coordinator):
    events: list[str] = []
    gesture_coordinator.async_add_gesture_listener(events.append)

    await _toggle_relay_externally(hass)
    await _toggle_relay_externally(hass)
    await asyncio.sleep(0.1)

    assert events == [EVENT_TYPE_DOUBLE_PRESS]


async def test_single_press_fires_press_event(hass, gesture_coordinator):
    """Anders als frueher (nur ab 2x etwas) feuert jetzt auch ein einzelner Press."""
    events: list[str] = []
    gesture_coordinator.async_add_gesture_listener(events.append)

    await _toggle_relay_externally(hass)
    await asyncio.sleep(0.1)

    assert events == [EVENT_TYPE_PRESS]


async def test_own_command_suppresses_gesture_edge(hass, gesture_coordinator):
    """Eigene Befehle zaehlen nicht als Geste (SPEC.md Abschnitt 5, "Eigene Befehle ausblenden")."""
    gesture_coordinator._mark_own_command()

    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()

    assert len(gesture_coordinator._primary_edges) == 0


async def test_gesture_disabled_never_fires(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP], gesture_enabled=False, gesture_window=0.05)
    coord.async_setup()
    events: list[str] = []
    coord.async_add_gesture_listener(events.append)

    await _toggle_relay_externally(hass)
    await _toggle_relay_externally(hass)
    await asyncio.sleep(0.1)

    assert events == []
    coord.async_unload()


# -- Virtuelle Presses (ueber HA ausgeloest) ---------------------------------


async def test_virtual_double_press_from_repeated_turn_on_calls(hass):
    hass.states.async_set(RELAY, "on")
    hass.states.async_set(LAMP, "on", {"brightness": 1})
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP], gesture_window=0.05)
    coord.async_setup()
    events: list[str] = []
    coord.async_add_gesture_listener(events.append)
    async_mock_service(hass, "light", "turn_on")

    # Erster Call schaltet die (bereits an stehende) Lampe nicht nochmal, zaehlt
    # aber als virtuelle Flanke; direkt danach ein zweiter Call.
    hass.states.async_set(LAMP, "off", {"supported_color_modes": ["brightness"]})
    await hass.async_block_till_done()
    await coord.async_turn_on()
    await coord.async_turn_on()
    await asyncio.sleep(0.1)

    assert events == [EVENT_TYPE_VIRTUAL_DOUBLE_PRESS]
    coord.async_unload()


async def test_turn_on_with_kwargs_is_not_a_virtual_press(hass, coordinator):
    events: list[str] = []
    coordinator.async_add_gesture_listener(events.append)
    async_mock_service(hass, "light", "turn_on")
    hass.states.async_set(RELAY, "on")
    await hass.async_block_till_done()

    await coordinator.async_turn_on(brightness=100)
    await asyncio.sleep(0.1)

    assert events == []


# -- Geraete-Event-Entity -----------------------------------------------------


@pytest.fixture
async def button_event_coordinator(hass):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(LAMP, "unavailable")
    hass.states.async_set(BUTTON_EVENT_ENTITY, "2026-01-01T00:00:00+00:00", {})
    await hass.async_block_till_done()

    coord = GatedLightCoordinator(hass, RELAY, [LAMP], button_event_entity_id=BUTTON_EVENT_ENTITY)
    coord.async_setup()
    yield coord
    coord.async_unload()


@pytest.mark.parametrize(
    ("raw_event_type", "expected"),
    [
        ("single_push", EVENT_TYPE_PRESS),
        ("double_push", EVENT_TYPE_DOUBLE_PRESS),
        ("long_push", EVENT_TYPE_LONG_PRESS),
    ],
)
async def test_button_event_entity_maps_known_types(
    hass, button_event_coordinator, raw_event_type, expected
):
    events: list[str] = []
    button_event_coordinator.async_add_gesture_listener(events.append)

    hass.states.async_set(
        BUTTON_EVENT_ENTITY, "2026-01-01T00:00:01+00:00", {"event_type": raw_event_type}
    )
    await hass.async_block_till_done()

    assert events == [expected]


async def test_button_event_entity_drops_unmappable_types(hass, button_event_coordinator):
    events: list[str] = []
    button_event_coordinator.async_add_gesture_listener(events.append)

    hass.states.async_set(
        BUTTON_EVENT_ENTITY, "2026-01-01T00:00:01+00:00", {"event_type": "triple_push"}
    )
    await hass.async_block_till_done()

    assert events == []
