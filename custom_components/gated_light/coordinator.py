"""Coordinator for Gated Light.

Owner der State-Mapping-Logik (Abschnitt 2), des Zyklus-Schutzes (Abschnitt 4),
der Presse-Erkennung (Abschnitt 5) und des Nachlaufs nach dem Einschalten
(Abschnitt 1).

Zum Nachlauf: die Integration schreibt **nicht** in die Konfiguration der Lampe
(kein `power_on_behavior`). Sie deckt nur die eine Luecke ab, in der die
Hardware etwas tut, das niemand wollen kann -- jemand schaltet ein und es bleibt
dunkel. Kommt die Lampe an hoch, hat sie ein konfiguriertes Startverhalten und
wird nicht angefasst.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .const import (
    AVAILABILITY_GESTURE_WINDOW_MULTIPLIER,
    DEFAULT_AVAILABILITY_GRACE_PERIOD,
    DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS,
    DEFAULT_ENSURE_LIGHT_ON,
    DEFAULT_GESTURE_ENABLED,
    DEFAULT_GESTURE_WINDOW,
    EVENT_TYPE_DOUBLE_PRESS,
    EVENT_TYPE_PRESS,
    EVENT_TYPE_VIRTUAL_DOUBLE_PRESS,
    EVENT_TYPE_VIRTUAL_PRESS,
    FULL_BRIGHTNESS,
    OWN_COMMAND_SUPPRESSION_SECONDS,
    map_foreign_event_type,
)
from .profiles import Profile, get_profile_for_entity

_LOGGER = logging.getLogger(__name__)

# Attribute, die von der primaeren Lampe nach aussen durchgereicht werden.
# Bei nicht verfuegbarer Lampe kommen sie aus der besten verfuegbaren Quelle,
# statt auf ONOFF zurueckzufallen -- Rangfolge und Begruendung stehen in
# get_attribute() (SPEC.md Abschnitt 2).
_PASSTHROUGH_ATTRS = (
    "supported_color_modes",
    "color_mode",
    "brightness",
    "color_temp_kelvin",
    "min_color_temp_kelvin",
    "max_color_temp_kelvin",
    "rgb_color",
    "rgbw_color",
    "rgbww_color",
    "xy_color",
    "hs_color",
    "effect_list",
    "effect",
    "supported_features",
)

_UNAVAILABLE_STATES = ("unavailable", "unknown", None)


class GatedLightCoordinator:
    """Bildet Relais + Lampe(n) auf eine einzige Light-Entity ab (SPEC.md Abschnitt 2)."""

    def __init__(
        self,
        hass: HomeAssistant,
        relay_entity_id: str,
        lamp_entity_ids: list[str],
        *,
        gesture_enabled: bool = DEFAULT_GESTURE_ENABLED,
        gesture_window: float = DEFAULT_GESTURE_WINDOW,
        button_event_entity_id: str | None = None,
        ensure_light_on: bool = DEFAULT_ENSURE_LIGHT_ON,
        double_press_full_brightness: bool = DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS,
    ) -> None:
        self.hass = hass
        self.relay_entity_id = relay_entity_id
        self.lamp_entity_ids = lamp_entity_ids

        self._gesture_enabled = gesture_enabled
        self._gesture_window = gesture_window
        self._button_event_entity_id = button_event_entity_id
        # Nachlauf nach dem Einschalten (SPEC.md Abschnitt 1): darf die
        # Integration eingreifen, wenn die Lampe aus hochkommt?
        self._ensure_light_on = ensure_light_on
        self._double_press_full_brightness = double_press_full_brightness

        self._listeners: list[Callable[[], None]] = []
        self._gesture_listeners: list[Callable[[str], None]] = []
        self._unsub_relay: Callable[[], None] | None = None
        self._unsub_lamp: Callable[[], None] | None = None
        self._unsub_button_event: Callable[[], None] | None = None

        self._relay_on_since: float | None = None
        self._last_known_attrs: dict[str, Any] = {}
        self._lamp_available_event = asyncio.Event()

        # Laufender Nachlauf-Task und die Sperre, die ihn stillhalten laesst,
        # solange ein turn_on mit expliziten Parametern selbst wartet.
        self._powerup_task: asyncio.Task[None] | None = None
        self._explicit_command_active = False

        self._profile = Profile()

        # Zyklus-Schutz (Abschnitt 4): Mindest-Aus-Dauer nach eigenem turn_off.
        self._last_own_off_at: float | None = None

        # Presse-Erkennung (Abschnitt 5): eigene Befehle ausblenden, sonst zwei
        # getrennte physische Detektoren (primaer = Relais-State, sekundaer =
        # Verfuegbarkeit) plus ein unabhaengiger virtueller Detektor.
        self._own_command_until: float = 0.0
        self._primary_edges: deque[float] = deque()
        self._secondary_edges: deque[float] = deque()
        self._virtual_edges: deque[float] = deque()
        self._primary_cancel: Callable[[], None] | None = None
        self._secondary_cancel: Callable[[], None] | None = None
        self._virtual_cancel: Callable[[], None] | None = None

    @property
    def primary_lamp_entity_id(self) -> str:
        return self.lamp_entity_ids[0]

    @callback
    def async_setup(self) -> None:
        """Auf Relais- und Lampen-State-Changes horchen."""
        self._profile = self._resolve_profile()

        self._unsub_relay = async_track_state_change_event(
            self.hass, [self.relay_entity_id], self._async_handle_relay_change
        )
        self._unsub_lamp = async_track_state_change_event(
            self.hass, [self.primary_lamp_entity_id], self._async_handle_lamp_change
        )
        if self._button_event_entity_id is not None:
            self._unsub_button_event = async_track_state_change_event(
                self.hass, [self._button_event_entity_id], self._async_handle_button_event
            )

        relay_state = self.relay_state
        if relay_state is not None and relay_state.state == "on":
            self._relay_on_since = self.hass.loop.time()

        lamp_state = self.lamp_state
        if lamp_state is not None:
            self._cache_lamp_attrs(lamp_state)
        if lamp_state is not None and lamp_state.state not in _UNAVAILABLE_STATES:
            self._lamp_available_event.set()

    def _resolve_profile(self) -> Profile:
        """Modell-Lookup fuer den Zyklus-Schutz (SPEC.md Abschnitt 3+4)."""
        return get_profile_for_entity(self.hass, self.primary_lamp_entity_id)

    @callback
    def async_unload(self) -> None:
        """Listener und offene Timer abmelden."""
        for unsub in (self._unsub_relay, self._unsub_lamp, self._unsub_button_event):
            if unsub is not None:
                unsub()
        for cancel in (self._primary_cancel, self._secondary_cancel, self._virtual_cancel):
            if cancel is not None:
                cancel()
        self._async_cancel_powerup_followup()

    def async_add_listener(self, update_callback: Callable[[], None]) -> Callable[[], None]:
        """Registriert einen Callback, der bei jeder Zustandsaenderung feuert."""
        self._listeners.append(update_callback)

        def _remove() -> None:
            self._listeners.remove(update_callback)

        return _remove

    def async_add_gesture_listener(self, gesture_callback: Callable[[str], None]) -> Callable[[], None]:
        """Registriert einen Callback, der bei einer erkannten Presse feuert (event.py)."""
        self._gesture_listeners.append(gesture_callback)

        def _remove() -> None:
            self._gesture_listeners.remove(gesture_callback)

        return _remove

    @callback
    def _async_update_listeners(self) -> None:
        for update_callback in self._listeners:
            update_callback()

    @callback
    def _async_handle_relay_change(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data["new_state"]
        old_state = event.data["old_state"]
        was_on = old_state is not None and old_state.state == "on"
        is_on = new_state is not None and new_state.state == "on"

        if is_on and not was_on:
            self._relay_on_since = self.hass.loop.time()
            self._async_maybe_record_gesture_edge(old_state)
            if not self._explicit_command_active:
                # Die Lampe haengt am Relais und bootet jetzt neu -- ihr alter
                # State ist ab hier nicht mehr aussagekraeftig. Ausgenommen der
                # Parameter-Pfad: der verwaltet das Event selbst und wartet
                # gerade darauf; ein Reset von hier wuerde ihn ohne Not in den
                # Timeout laufen lassen, falls die Relais-Meldung erst nach dem
                # Boot der Lampe eintrudelt.
                self._lamp_available_event.clear()
            self._async_schedule_powerup_followup()
        elif not is_on:
            self._relay_on_since = None
            self._async_cancel_powerup_followup()

        self._async_update_listeners()

    @callback
    def _async_handle_lamp_change(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data["new_state"]
        if new_state is not None:
            # Auch aus einem `unavailable`-State: die Capability-Attribute
            # stehen dort weiterhin (siehe get_attribute).
            self._cache_lamp_attrs(new_state)
        if new_state is not None and new_state.state not in _UNAVAILABLE_STATES:
            self._lamp_available_event.set()
        else:
            self._lamp_available_event.clear()

        self._async_update_listeners()

    def _cache_lamp_attrs(self, state: State) -> None:
        for attr in _PASSTHROUGH_ATTRS:
            value = state.attributes.get(attr)
            if value is not None or self._is_no_effect(state, attr):
                self._last_known_attrs[attr] = value

    @staticmethod
    def _is_no_effect(state: State, name: str) -> bool:
        """True, wenn die Lampe ausdruecklich meldet, dass kein Effekt laeuft.

        Bei eingeschalteter Lampe ist `effect: None` eine Aussage, keine
        Luecke -- ein Rueckfall auf den letzten Effekt waere falsch.
        """
        return (
            name == "effect"
            and state.state == "on"
            and name in state.attributes
            and state.attributes[name] is None
        )

    @callback
    def async_restore_lamp_attrs(self, attributes: Mapping[str, Any]) -> None:
        """Zuletzt bekannte Faehigkeiten aus einem gespeicherten Zustand uebernehmen.

        Quelle ist der wiederhergestellte Zustand der eigenen Entity
        (light.py, RestoreEntity) -- ohne das waere der Cache nach einem
        HA-Neustart leer und die Entity fiele auf ONOFF zurueck, solange die
        Lampe stromlos ist: aus einem Dimmer wuerde ein blosser Schalter
        (SPEC.md Abschnitt 2, "Durchgereichte Faehigkeiten"). Werte, die
        bereits live von der Lampe kommen, werden nicht ueberschrieben.
        """
        for attr in _PASSTHROUGH_ATTRS:
            if attr in attributes and attr not in self._last_known_attrs:
                self._last_known_attrs[attr] = attributes[attr]

    # -- Presse-Erkennung (SPEC.md Abschnitt 5) ------------------------------

    @callback
    def _async_handle_button_event(self, event: Event[EventStateChangedData]) -> None:
        """Presse-Events direkt von einer angebundenen Geraete-Event-Entity.

        Laeuft parallel zur eigenen Relais-Erkennung, nicht exklusiv -- das
        Geraet hat bereits selbst gezaehlt, daher kein eigenes Zeitfenster.
        """
        if not self._gesture_enabled:
            return
        new_state = event.data["new_state"]
        if new_state is None:
            return
        raw = new_state.attributes.get("event_type")
        if not raw:
            return
        mapped = map_foreign_event_type(str(raw))
        if mapped is None:
            _LOGGER.debug(
                "Geraete-Event-Entity %s: event_type '%s' nicht abbildbar, verworfen",
                self._button_event_entity_id,
                raw,
            )
            return
        self._async_fire_gesture(mapped)

    @callback
    def _async_maybe_record_gesture_edge(self, old_state: State | None) -> None:
        if not self._gesture_enabled:
            return

        now = self.hass.loop.time()
        if now < self._own_command_until:
            # Eigene Befehle zaehlen nicht als Geste ("Eigene Befehle ausblenden").
            return

        was_unavailable = old_state is None or old_state.state in _UNAVAILABLE_STATES
        if was_unavailable:
            # Sekundaerer Detektor: Relais war komplett stromlos (dummer
            # Schalter davor) und kommt jetzt direkt als "on" zurueck.
            self._secondary_edges.append(now)
            if self._secondary_cancel is not None:
                self._secondary_cancel()
            window = self._gesture_window * AVAILABILITY_GESTURE_WINDOW_MULTIPLIER
            self._secondary_cancel = async_call_later(self.hass, window, self._async_eval_secondary)
        else:
            # Primaerer Detektor: normale off->on-Flanke am Relais selbst.
            self._primary_edges.append(now)
            if self._primary_cancel is not None:
                self._primary_cancel()
            self._primary_cancel = async_call_later(
                self.hass, self._gesture_window, self._async_eval_primary
            )

    @callback
    def _async_maybe_record_virtual_edge(self) -> None:
        if not self._gesture_enabled:
            return

        now = self.hass.loop.time()
        self._virtual_edges.append(now)
        if self._virtual_cancel is not None:
            self._virtual_cancel()
        self._virtual_cancel = async_call_later(self.hass, self._gesture_window, self._async_eval_virtual)

    @callback
    def _async_eval_primary(self, _now: Any) -> None:
        self._primary_cancel = None
        count = len(self._primary_edges)
        self._primary_edges.clear()
        self._async_maybe_fire_gesture(
            count, EVENT_TYPE_PRESS, EVENT_TYPE_DOUBLE_PRESS, physical=True
        )

    @callback
    def _async_eval_secondary(self, _now: Any) -> None:
        self._secondary_cancel = None
        count = len(self._secondary_edges)
        self._secondary_edges.clear()
        self._async_maybe_fire_gesture(
            count, EVENT_TYPE_PRESS, EVENT_TYPE_DOUBLE_PRESS, physical=True
        )

    @callback
    def _async_eval_virtual(self, _now: Any) -> None:
        self._virtual_cancel = None
        count = len(self._virtual_edges)
        self._virtual_edges.clear()
        self._async_maybe_fire_gesture(
            count, EVENT_TYPE_VIRTUAL_PRESS, EVENT_TYPE_VIRTUAL_DOUBLE_PRESS, physical=False
        )

    @callback
    def _async_maybe_fire_gesture(
        self, count: int, single_event: str, double_event: str, *, physical: bool
    ) -> None:
        if count <= 0:
            return

        if count >= 2 and physical and self._ensure_light_on:
            # Mehrfaches Ein-Schalten am Netzschalter ist eine bewusste Geste.
            # Der einfache Nachlauf wurde bei der zweiten Flanke verworfen
            # (_async_schedule_powerup_followup), hier kommt sein Ersatz: volle
            # Helligkeit, oder -- wenn abgeschaltet -- dasselbe wie beim ersten
            # Ein-Schalten. Ein Doppeltipp im Dashboard zaehlt bewusst nicht,
            # der ist keine Geste, sondern Ungeduld.
            self._async_start_powerup_followup(
                {"brightness": FULL_BRIGHTNESS} if self._double_press_full_brightness else None
            )

        event_type = single_event if count == 1 else double_event
        self._async_fire_gesture(event_type)

    @callback
    def _async_fire_gesture(self, event_type: str) -> None:
        _LOGGER.debug("Presse erkannt an %s: %s", self.relay_entity_id, event_type)
        for listener in self._gesture_listeners:
            listener(event_type)

    # -- State-Mapping (SPEC.md Abschnitt 2) ----------------------------------

    @property
    def relay_state(self) -> State | None:
        return self.hass.states.get(self.relay_entity_id)

    @property
    def lamp_state(self) -> State | None:
        return self.hass.states.get(self.primary_lamp_entity_id)

    @property
    def relay_domain(self) -> str:
        return self.relay_entity_id.split(".", 1)[0]

    def _lamp_within_grace_period(self) -> bool:
        if self._relay_on_since is None:
            return False
        return (self.hass.loop.time() - self._relay_on_since) < DEFAULT_AVAILABILITY_GRACE_PERIOD

    @property
    def available(self) -> bool:
        """False nur, wenn das Relais selbst unavailable ist (SPEC.md Abschnitt 2)."""
        relay_state = self.relay_state
        return relay_state is not None and relay_state.state != "unavailable"

    @property
    def is_on(self) -> bool | None:
        relay_state = self.relay_state
        if relay_state is None or relay_state.state == "unavailable":
            return None
        if relay_state.state != "on":
            return False

        # Relais an: die (primaere) Lampe schlaegt den Zustand, sobald sie
        # verfuegbar ist (z.B. jemand hat sie separat ausgeschaltet). Solange
        # sie noch nicht verfuegbar ist (Grace-Period), gilt der erwartete
        # Zielzustand "an", damit die UI nicht flackert (SPEC.md Abschnitt 2).
        lamp_state = self.lamp_state
        if lamp_state is not None and lamp_state.state not in _UNAVAILABLE_STATES:
            return lamp_state.state == "on"
        return True

    @property
    def lamp_permanently_unavailable(self) -> bool:
        """Relais an, Lampe fehlt ueber die Grace-Period hinaus.

        Reines Diagnose-Signal: die kombinierte Entity bleibt trotzdem
        verfuegbar und bedienbar (SPEC.md Abschnitt 2) -- sie ist die einzige
        sichtbare Entity des Geraets und darf nicht verschwinden, nur weil eine
        WLAN-Lampe gerade nicht antwortet.
        """
        relay_state = self.relay_state
        if relay_state is None or relay_state.state != "on":
            return False
        lamp_state = self.lamp_state
        lamp_missing = lamp_state is None or lamp_state.state in _UNAVAILABLE_STATES
        return lamp_missing and not self._lamp_within_grace_period()

    def get_attribute(self, name: str) -> Any:
        """Lampen-Attribut (primaere Lampe) aus der jeweils besten Quelle.

        Reihenfolge, absichtlich in dieser Rangfolge (SPEC.md Abschnitt 2):

        1. **Der State der Lampe -- auch ein `unavailable`.** Home Assistant
           laesst Capability-Attribute (`supported_color_modes`,
           `min`/`max_color_temp_kelvin`, `effect_list`, `supported_features`)
           an einer Entity stehen, egal ob sie verfuegbar ist: sie werden in
           `helpers/entity.py::__async_calculate_state` vor der
           Verfuegbarkeitspruefung geschrieben, und eine noch gar nicht geladene
           Entity bekommt sie als `restored`-State aus dem Entity-Registry.
           Genau diese Werte hier wegzuwerfen war der Grund, warum eine frisch
           angelegte gated_light-Entity mit stromloser Lampe als reiner Schalter
           erschien.
        2. **Der Registry-Eintrag der Lampe.** Dauerhafte Quelle, existiert auch
           dann, wenn es (noch) gar keinen State gibt.
        3. Der zuletzt live gesehene Wert (auch ueber Neustarts, siehe
           `async_restore_lamp_attrs`). Nur fuer die dynamischen Werte
           (Helligkeit, Farbe, Effekt) relevant -- die stehen bei
           ausgeschalteter oder fehlender Lampe nirgends sonst.

        Ausnahme: meldet eine eingeschaltete Lampe `effect: None`, gilt das
        ohne Rueckfall (siehe `_is_no_effect`).
        """
        lamp_state = self.lamp_state
        if lamp_state is not None and name in lamp_state.attributes:
            value = lamp_state.attributes[name]
            if value is not None or self._is_no_effect(lamp_state, name):
                return value
        if (value := self._registry_attribute(name)) is not None:
            return value
        return self._last_known_attrs.get(name)

    def _registry_attribute(self, name: str) -> Any:
        """Faehigkeit aus dem Entity-Registry-Eintrag der Lampe.

        `capabilities` und `supported_features` stehen dort dauerhaft --
        geschrieben von der besitzenden Integration, unabhaengig davon, ob die
        Lampe gerade Strom hat.
        """
        registry_entry = er.async_get(self.hass).async_get(self.primary_lamp_entity_id)
        if registry_entry is None:
            return None
        if name == "supported_features":
            return registry_entry.supported_features
        return (registry_entry.capabilities or {}).get(name)

    # -- Nachlauf nach dem Einschalten (SPEC.md Abschnitt 1) ------------------

    @callback
    def _async_schedule_powerup_followup(self) -> None:
        """Nach einer off->on-Flanke am Relais pruefen, ob wirklich Licht kommt.

        Laeuft fuer *jede* Flanke, egal wer sie ausgeloest hat -- der
        Netzschalter an der Wand ist genau der Fall, um den es hier geht, und
        den sieht die Integration nur so.

        Zwei Ausnahmen: ein `turn_on` mit expliziten Parametern wartet selbst
        (`_explicit_command_active`), und die zweite Flanke einer Mehrfach-
        Presse gehoert der Gesten-Auswertung, die dann ihren eigenen Nachlauf
        startet (`_async_maybe_fire_gesture`).
        """
        if not self._ensure_light_on or self._explicit_command_active:
            return
        if len(self._primary_edges) > 1 or len(self._secondary_edges) > 1:
            self._async_cancel_powerup_followup()
            return
        self._async_start_powerup_followup(None)

    @callback
    def _async_start_powerup_followup(self, target: dict[str, Any] | None) -> None:
        """Startet den Nachlauf als Hintergrund-Task.

        Bewusst `async_create_background_task`: der ausloesende Service-Call
        soll nicht die Bootzeit der Lampe lang blockieren, der Task soll den
        HA-Start nicht aufhalten und beim Herunterfahren automatisch abbrechen.
        """
        self._async_cancel_powerup_followup()
        self._powerup_task = self.hass.async_create_background_task(
            self._async_powerup_followup(target),
            f"gated_light powerup {self.relay_entity_id}",
            eager_start=False,
        )

    @callback
    def _async_cancel_powerup_followup(self) -> None:
        if self._powerup_task is not None and not self._powerup_task.done():
            self._powerup_task.cancel()
        self._powerup_task = None

    async def _async_powerup_followup(self, target: dict[str, Any] | None) -> None:
        """Wartet auf die Lampe und greift nur ein, wenn es noetig ist.

        `target is None` ist der einfache Fallback: einschalten, aber **nur**,
        wenn die Lampe aus hochgekommen ist, und ohne jeden Parameter -- ueber
        Helligkeit und Farbe entscheidet die Birne. Kam sie an hoch, hat sie ein
        konfiguriertes Startverhalten, das uns nichts angeht (SPEC.md
        Abschnitt 1).

        Ein gesetztes `target` stammt aus einer bewussten Geste (2x
        Ein-Schalten) und wird unabhaengig vom Lampenzustand durchgereicht.
        """
        try:
            await asyncio.wait_for(
                self._lamp_available_event.wait(), timeout=DEFAULT_AVAILABILITY_GRACE_PERIOD
            )
        except TimeoutError:
            # Kein frisches Lebenszeichen. Manche Integrationen (z.B.
            # Zigbee2MQTT) lassen den letzten Zustand minutenlang stehen, statt
            # die Entity unavailable zu melden -- kommt die Lampe dann im selben
            # Zustand hoch, gibt es gar keinen State-Change, auf den wir warten
            # koennten. In dem Fall auf den vorliegenden Zustand zurueckfallen;
            # ist auch der unavailable, ist die Lampe wirklich weg.
            lamp_state = self.lamp_state
            if lamp_state is None or lamp_state.state in _UNAVAILABLE_STATES:
                _LOGGER.warning(
                    "Lampe %s wurde nach dem Einschalten von %s nicht innerhalb von %s s "
                    "verfuegbar",
                    self.primary_lamp_entity_id,
                    self.relay_entity_id,
                    DEFAULT_AVAILABILITY_GRACE_PERIOD,
                )
                return

        if not self._relay_is_on():
            # Waehrend des Wartens wieder ausgeschaltet worden.
            return

        if target is None:
            if self._lamp_is_on():
                return
            target = {}
        await self._async_forward_to_lamp(target)

    # -- Befehle (SPEC.md Abschnitt 2+4) --------------------------------------

    def _mark_own_command(self) -> None:
        self._own_command_until = self.hass.loop.time() + OWN_COMMAND_SUPPRESSION_SECONDS

    async def async_turn_off(self) -> None:
        """Relais aus. Kein Soft-Off, kein Settle-Delay (SPEC.md Abschnitt 2)."""
        self._mark_own_command()
        await self.hass.services.async_call(
            self.relay_domain, "turn_off", {"entity_id": self.relay_entity_id}, blocking=True
        )
        self._mark_own_command()
        self._last_own_off_at = self.hass.loop.time()

    async def _async_turn_on_relay(self) -> None:
        """Relais an, mit Zyklus-Schutz (SPEC.md Abschnitt 4)."""
        if self._last_own_off_at is not None:
            remaining = self._profile.min_off_seconds - (
                self.hass.loop.time() - self._last_own_off_at
            )
            if remaining > 0:
                _LOGGER.debug(
                    "Zyklus-Schutz: %s wartet noch %.1fs vor dem Wiedereinschalten",
                    self.relay_entity_id,
                    remaining,
                )
                await asyncio.sleep(remaining)

        self._mark_own_command()
        await self.hass.services.async_call(
            self.relay_domain, "turn_on", {"entity_id": self.relay_entity_id}, blocking=True
        )
        self._mark_own_command()

    def _lamp_is_on(self) -> bool:
        lamp_state = self.lamp_state
        return lamp_state is not None and lamp_state.state == "on"

    def _relay_is_on(self) -> bool:
        relay_state = self.relay_state
        return relay_state is not None and relay_state.state == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        """turn_on je nach Zustand (SPEC.md Abschnitt 2, Tabelle).

        Zielbild: Relais an und Lampe verfuegbar -> die Lampe entscheidet, ob
        sie an ist. Ein Toggle auf gated_light schaltet dann die Lampe selbst
        ein/aendert ihre Parameter, statt sich auf den (bereits an stehenden)
        Relaiszustand zu verlassen.
        """
        if not kwargs:
            # Virtuelle Presse: jeder parameterlose turn_on-Call auf die
            # gated_light-Entity selbst, unabhaengig vom Relais-Zustand.
            self._async_maybe_record_virtual_edge()

        if self._relay_is_on():
            if kwargs or not self._lamp_is_on():
                await self._async_forward_to_lamp(kwargs)
            return

        if not kwargs:
            # Relais an -- und fertig. Bleibt die Lampe danach aus, greift der
            # Nachlauf auf der Relais-Flanke (_async_schedule_powerup_followup).
            # Der Service-Call muss dafuer nicht die Bootzeit lang blockieren.
            await self._async_turn_on_relay()
            return

        # Explizite Parameter muessen ankommen -- der einzige Pfad, der hier
        # selbst wartet (SPEC.md Abschnitt 2). Der Nachlauf haelt solange still,
        # sonst wuerden beide dieselbe Lampe anfassen.
        self._explicit_command_active = True
        try:
            self._lamp_available_event.clear()
            await self._async_turn_on_relay()
            try:
                await asyncio.wait_for(
                    self._lamp_available_event.wait(),
                    timeout=DEFAULT_AVAILABILITY_GRACE_PERIOD,
                )
            except TimeoutError:
                # Fixer Timeout aus Phase 1: Parameter werden auch bei
                # ausbleibender Lampe gesetzt.
                _LOGGER.warning(
                    "Lampe %s wurde nach dem Einschalten von %s nicht innerhalb von %s s "
                    "verfuegbar",
                    self.primary_lamp_entity_id,
                    self.relay_entity_id,
                    DEFAULT_AVAILABILITY_GRACE_PERIOD,
                )
            await self._async_forward_to_lamp(kwargs)
        finally:
            self._explicit_command_active = False

    async def _async_forward_to_lamp(self, kwargs: dict[str, Any]) -> None:
        await self.hass.services.async_call(
            "light", "turn_on", {"entity_id": self.lamp_entity_ids, **kwargs}, blocking=True
        )
