"""Discovery-Heuristik fuer Setup-Vorschlaege (SPEC.md Abschnitt 7, Phase 4).

Liefert Vorschlaege fuer Relais/Lampe-Paare, die der Nutzer im Config Flow nur
noch bestaetigen muss -- nichts wird automatisch uebernommen. Ein Vorschlag
braucht immer einen Area-Match; Namensaehnlichkeit und (falls Recorder-History
vorhanden) eine Verfuegbarkeits-Korrelation zwischen Lampe und Switch fliessen
als Bonus-Score ein.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_LAMP_ENTITIES, CONF_RELAY_ENTITY, DOMAIN

_LOGGER = logging.getLogger(__name__)

_RELAY_DOMAINS = ("switch", "light")

# Wie weit zurueck in der Recorder-History nach Korrelation gesucht wird.
_HISTORY_LOOKBACK = timedelta(days=7)
# Mindestanzahl abgeschlossener Aus-Perioden des Switches, damit ein
# Korrelations-Score ueberhaupt vertraut wird -- sonst waere ein einziger
# Zufallstreffer schon "100% Korrelation".
_MIN_OFF_TRANSITIONS = 2
# Toleranz, wie schnell die Lampe nach dem Switch-Flankenwechsel reagieren muss,
# um noch als korreliert zu gelten (Boot-/Meldeverzoegerung einrechnen).
_CORRELATION_TOLERANCE = timedelta(seconds=45)

# Score-Schwelle, ab der ueberhaupt vorgeschlagen wird, und wie viele Vorschlaege
# maximal zurueckgegeben werden.
_MIN_SUGGESTION_SCORE = 0.3
_MAX_SUGGESTIONS = 5


@dataclass
class DiscoveryCandidate:
    """Ein vorgeschlagenes Relais/Lampe-Paar mit den Score-Bestandteilen."""

    relay_entity_id: str
    lamp_entity_id: str
    score: float
    name_similarity: float
    correlation_score: float | None  # None == keine/zu wenig History-Daten
    area_name: str | None


def _entity_area_id(
    hass: HomeAssistant, ent_reg: er.EntityRegistry, dev_reg: dr.DeviceRegistry, entity_id: str
) -> str | None:
    """Area der Entity -- eigene Zuordnung geht vor der des Geraets."""
    entry = ent_reg.async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id:
        return entry.area_id
    if entry.device_id:
        device = dev_reg.async_get(entry.device_id)
        if device is not None:
            return device.area_id
    return None


def _friendly_name(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    if state is not None:
        return state.attributes.get("friendly_name", entity_id)
    return entity_id


def _name_similarity(name_a: str, name_b: str) -> float:
    return SequenceMatcher(None, name_a.lower(), name_b.lower()).ratio()


def _already_configured_entities(hass: HomeAssistant) -> set[str]:
    """Relais/Lampen, die bereits in einem gated_light-Entry stecken."""
    used: set[str] = set()
    for entry in hass.config_entries.async_entries(DOMAIN):
        used.add(entry.data.get(CONF_RELAY_ENTITY, ""))
        used.update(entry.data.get(CONF_LAMP_ENTITIES, []))
    used.discard("")
    return used


async def _async_correlation_score(
    hass: HomeAssistant, relay_entity_id: str, lamp_entity_id: str
) -> float | None:
    """Prueft, ob die Lampe genau dann `unavailable` wird, wenn das Relais `off` geht.

    None, wenn kein Recorder verfuegbar ist oder zu wenig Aus-Perioden in der
    History liegen, um dem Ergebnis zu vertrauen (SPEC.md Abschnitt 7).
    """
    try:
        from homeassistant.components.recorder import history
    except ImportError:
        return None

    end_time = dt_util.utcnow()
    start_time = end_time - _HISTORY_LOOKBACK

    def _fetch() -> dict[str, list]:
        return history.get_significant_states(
            hass,
            start_time,
            end_time,
            entity_ids=[relay_entity_id, lamp_entity_id],
            significant_changes_only=False,
        )

    try:
        states_by_entity = await hass.async_add_executor_job(_fetch)
    except Exception:  # Recorder nicht bereit/kein DB-Zugriff -- kein harter Fehler
        _LOGGER.debug("Recorder-History fuer %s/%s nicht verfuegbar", relay_entity_id, lamp_entity_id, exc_info=True)
        return None

    relay_states = states_by_entity.get(relay_entity_id, [])
    lamp_states = states_by_entity.get(lamp_entity_id, [])
    if not relay_states or not lamp_states:
        return None

    off_periods: list[tuple[datetime, datetime | None]] = []
    period_start: datetime | None = None
    for state in relay_states:
        if state.state == "off" and period_start is None:
            period_start = state.last_changed
        elif state.state != "off" and period_start is not None:
            off_periods.append((period_start, state.last_changed))
            period_start = None
    if period_start is not None:
        off_periods.append((period_start, None))  # laeuft noch bis jetzt

    completed_periods = [p for p in off_periods if p[1] is not None]
    if len(completed_periods) < _MIN_OFF_TRANSITIONS:
        return None

    def _lamp_state_at(moment: datetime) -> str | None:
        current: str | None = None
        for state in lamp_states:
            if state.last_changed > moment:
                break
            current = state.state
        return current

    matched = 0
    for off_start, off_end in completed_periods:
        assert off_end is not None
        became_unavailable = _lamp_state_at(off_start + _CORRELATION_TOLERANCE) == "unavailable"
        recovered_after = _lamp_state_at(off_end + _CORRELATION_TOLERANCE)
        recovered = recovered_after is not None and recovered_after != "unavailable"
        if became_unavailable and recovered:
            matched += 1

    return matched / len(completed_periods)


async def async_suggest_pairs(hass: HomeAssistant) -> list[DiscoveryCandidate]:
    """Vorschlaege fuer Relais/Lampe-Paare, sortiert nach Score absteigend.

    Hartes Kriterium: gleiche Area. Namensaehnlichkeit und (optional)
    History-Korrelation bestimmen den Score innerhalb dessen.
    """
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    area_reg = ar.async_get(hass)
    used_entities = _already_configured_entities(hass)

    lamp_ids = [
        entity_id
        for entity_id in hass.states.async_entity_ids("light")
        if entity_id not in used_entities
    ]
    relay_ids: list[str] = []
    for domain in _RELAY_DOMAINS:
        relay_ids.extend(
            entity_id
            for entity_id in hass.states.async_entity_ids(domain)
            if entity_id not in used_entities
        )

    candidates: list[DiscoveryCandidate] = []
    for lamp_id in lamp_ids:
        lamp_area = _entity_area_id(hass, ent_reg, dev_reg, lamp_id)
        if lamp_area is None:
            continue
        lamp_name = _friendly_name(hass, lamp_id)

        for relay_id in relay_ids:
            if relay_id == lamp_id:
                continue
            if _entity_area_id(hass, ent_reg, dev_reg, relay_id) != lamp_area:
                continue

            name_similarity = _name_similarity(lamp_name, _friendly_name(hass, relay_id))
            correlation_score = await _async_correlation_score(hass, relay_id, lamp_id)

            score = (
                0.5 * name_similarity + 0.5 * correlation_score
                if correlation_score is not None
                else name_similarity
            )
            if score < _MIN_SUGGESTION_SCORE:
                continue

            area_entry = area_reg.async_get_area(lamp_area)
            candidates.append(
                DiscoveryCandidate(
                    relay_entity_id=relay_id,
                    lamp_entity_id=lamp_id,
                    score=score,
                    name_similarity=name_similarity,
                    correlation_score=correlation_score,
                    area_name=area_entry.name if area_entry else None,
                )
            )

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates[:_MAX_SUGGESTIONS]
