"""Tests for discovery.py (SPEC.md Abschnitt 7, Phase 4)."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.util import dt as dt_util

from custom_components.gated_light.const import (
    CONF_LAMP_ENTITIES,
    CONF_RELAY_ENTITY,
    DOMAIN,
)
from custom_components.gated_light.discovery import async_suggest_pairs

RELAY = "switch.buero_a_switch_0"
LAMP = "light.birne_buero_a"


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def _register_in_area(hass, entity_id: str, domain: str, area_id: str) -> None:
    """Registriert `entity_id` in der Entity-Registry und weist sie einer Area zu.

    Muss vor `hass.states.async_set(entity_id, ...)` laufen -- sonst weicht
    `async_get_or_create` dem bereits belegten Namen aus und vergibt einen
    anderen `entity_id` als erwartet.
    """
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import entity_registry as er

    ar.async_get(hass).async_get_or_create(area_id)
    ent_reg = er.async_get(hass)
    object_id = entity_id.split(".", 1)[1]
    entry = ent_reg.async_get_or_create(domain, "test", object_id, suggested_object_id=object_id)
    assert entry.entity_id == entity_id
    ent_reg.async_update_entity(entity_id, area_id=area_id)


async def test_no_area_match_yields_no_candidates(hass):
    hass.states.async_set(RELAY, "off", {"friendly_name": "Buero A Switch"})
    hass.states.async_set(LAMP, "off", {"friendly_name": "Birne Buero A"})
    await hass.async_block_till_done()

    candidates = await async_suggest_pairs(hass)

    assert candidates == []


async def test_same_area_and_similar_name_yields_candidate(hass, monkeypatch):
    monkeypatch.setattr(
        "custom_components.gated_light.discovery._async_correlation_score",
        _no_history,
    )
    await _register_in_area(hass, RELAY, "switch", "buero")
    await _register_in_area(hass, LAMP, "light", "buero")
    hass.states.async_set(RELAY, "off", {"friendly_name": "Buero A Switch"})
    hass.states.async_set(LAMP, "off", {"friendly_name": "Buero A Birne"})
    await hass.async_block_till_done()

    candidates = await async_suggest_pairs(hass)

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.relay_entity_id == RELAY
    assert candidate.lamp_entity_id == LAMP
    assert candidate.correlation_score is None
    assert candidate.area_name is not None


async def test_already_configured_entities_are_excluded(hass, monkeypatch):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    monkeypatch.setattr(
        "custom_components.gated_light.discovery._async_correlation_score",
        _no_history,
    )
    await _register_in_area(hass, RELAY, "switch", "buero")
    await _register_in_area(hass, LAMP, "light", "buero")
    hass.states.async_set(RELAY, "off", {"friendly_name": "Buero A Switch"})
    hass.states.async_set(LAMP, "off", {"friendly_name": "Buero A Birne"})
    await hass.async_block_till_done()

    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_RELAY_ENTITY: RELAY, CONF_LAMP_ENTITIES: [LAMP]}
    )
    entry.add_to_hass(hass)

    candidates = await async_suggest_pairs(hass)

    assert candidates == []


async def test_correlation_score_from_history(hass, monkeypatch):
    now = dt_util.utcnow()

    def fake_get_significant_states(hass_, start_time, end_time, entity_ids, **kwargs):
        return {
            RELAY: [
                SimpleNamespace(state="on", last_changed=now - timedelta(hours=3)),
                SimpleNamespace(state="off", last_changed=now - timedelta(hours=2)),
                SimpleNamespace(state="on", last_changed=now - timedelta(hours=1, minutes=58)),
                SimpleNamespace(state="off", last_changed=now - timedelta(minutes=30)),
                SimpleNamespace(state="on", last_changed=now - timedelta(minutes=28)),
            ],
            LAMP: [
                SimpleNamespace(state="on", last_changed=now - timedelta(hours=3)),
                SimpleNamespace(
                    state="unavailable", last_changed=now - timedelta(hours=2) + timedelta(seconds=5)
                ),
                SimpleNamespace(state="on", last_changed=now - timedelta(hours=1, minutes=58) + timedelta(seconds=5)),
                SimpleNamespace(
                    state="unavailable", last_changed=now - timedelta(minutes=30) + timedelta(seconds=5)
                ),
                SimpleNamespace(state="on", last_changed=now - timedelta(minutes=28) + timedelta(seconds=5)),
            ],
        }

    monkeypatch.setattr(
        "homeassistant.components.recorder.history.get_significant_states",
        fake_get_significant_states,
    )
    await _register_in_area(hass, RELAY, "switch", "buero")
    await _register_in_area(hass, LAMP, "light", "buero")
    hass.states.async_set(RELAY, "off", {"friendly_name": "Buero A Switch"})
    hass.states.async_set(LAMP, "off", {"friendly_name": "Voellig anderer Name"})
    await hass.async_block_till_done()

    candidates = await async_suggest_pairs(hass)

    assert len(candidates) == 1
    assert candidates[0].correlation_score == 1.0


async def _no_history(hass, relay_entity_id, lamp_entity_id):
    return None
