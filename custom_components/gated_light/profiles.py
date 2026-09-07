"""Modell -> Mindest-Aus-Dauer / Reset-Schwelle.

Kuratierte Datei, siehe SPEC.md Abschnitt 4 und 8. Werte hier sind noch NICHT
verifiziert (Platzhalter) -- Nutzer erweitern per PR, nachdem an echter
Hardware getestet wurde. Nicht aus dem Kopf schreiben oder raten.
"""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

# TODO(Phase 3): kuratierte Eintraege je Modell/Hersteller.
# Beispiel-Form (noch unverifiziert):
# PROFILES = {
#     "tuya_generic": {"min_off_seconds": 5, "reset_threshold": 3},
#     "ikea_tradfri": {"min_off_seconds": 3, "reset_threshold": 6},
# }
PROFILES: dict[str, dict[str, int]] = {}

DEFAULT_MIN_OFF_SECONDS = 5

# Konservativer Default fuer unbekannte Modelle (SPEC.md Abschnitt 5,
# "Hardware-Risiko"): 2 Zyklen gelten fast ueberall als unkritisch, 3 wird
# grenzwertig -- solange kein kuratierter Wert vorliegt, wird bereits bei 3
# gewarnt.
DEFAULT_RESET_THRESHOLD = 3


@dataclass(frozen=True)
class Profile:
    """Aufgeloeste Werte fuer ein Modell, mit Defaults fuer Unbekanntes."""

    min_off_seconds: int = DEFAULT_MIN_OFF_SECONDS
    reset_threshold: int = DEFAULT_RESET_THRESHOLD


def model_key(manufacturer: str | None, model: str | None) -> str | None:
    """Normalisiert Hersteller+Modell zu einem PROFILES-Schluessel.

    None, wenn beides fehlt -- dann gibt es nichts, wonach nachgeschlagen
    werden koennte.
    """
    parts = [part.strip().lower().replace(" ", "_") for part in (manufacturer, model) if part]
    return "_".join(parts) if parts else None


def get_profile(manufacturer: str | None, model: str | None) -> Profile:
    """Profil fuer ein Modell, mit konservativem Default fuer Unbekanntes."""
    key = model_key(manufacturer, model)
    entry = PROFILES.get(key) if key is not None else None
    if entry is None:
        return Profile()
    return Profile(
        min_off_seconds=entry.get("min_off_seconds", DEFAULT_MIN_OFF_SECONDS),
        reset_threshold=entry.get("reset_threshold", DEFAULT_RESET_THRESHOLD),
    )


def get_profile_for_entity(hass: HomeAssistant, entity_id: str) -> Profile:
    """Profil ueber das Geraet einer Entity (z.B. der Lampe) aufloesen.

    Gemeinsam von coordinator.py (Zyklus-Schutz) und config_flow.py
    (Warnung bei niedriger Reset-Schwelle, SPEC.md Abschnitt 3) genutzt.
    """
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get(entity_id)
    if entry is None or entry.device_id is None:
        return get_profile(None, None)

    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(entry.device_id)
    if device is None:
        return get_profile(None, None)
    return get_profile(device.manufacturer, device.model)
