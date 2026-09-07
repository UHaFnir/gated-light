"""Config flow for Gated Light.

Der Flow fasst nur die Auswahl zusammen und legt den Entry an -- er fasst
**keine** fremde Hardware an (SPEC.md Abschnitt 1). Der frueher hier
ausgefuehrte Probe, der `power_on_behavior` der Lampe umgeschrieben hat, ist
ersatzlos entfallen; an seine Stelle tritt der Nachlauf im Coordinator.

Der Bestaetigungsschritt (`async_step_confirm`) erscheint nur noch, wenn es
tatsaechlich etwas zu warnen gibt -- aktuell die niedrige Reset-Schwelle eines
Lampenmodells bei aktiver Presse-Erkennung (SPEC.md Abschnitt 5,
"Hardware-Risiko"). Ohne Warnung wird der Entry direkt angelegt.

Wichtig: Die initiale Einrichtung (`async_step_manual`) und die nachtraegliche
Konfiguration (`GatedLightOptionsFlow.async_step_init`) verwenden bewusst
**dieselbe** Schema-Funktion (`_full_schema`) -- es darf nie ein Feld geben,
das nur an einer der beiden Stellen aenderbar ist.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import SectionConfig, section
from homeassistant.helpers import selector

from .const import (
    CONF_ADVANCED,
    CONF_BUTTON_EVENT_ENTITY,
    CONF_DOUBLE_PRESS_FULL_BRIGHTNESS,
    CONF_ENSURE_LIGHT_ON,
    CONF_GESTURE_ENABLED,
    CONF_GESTURE_WINDOW,
    CONF_LAMP_ENTITIES,
    CONF_NAME,
    CONF_RELAY_ENTITY,
    CONF_SHOW_LAMPS,
    CONF_SHOW_RELAY,
    DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS,
    DEFAULT_ENSURE_LIGHT_ON,
    DEFAULT_GESTURE_ENABLED,
    DEFAULT_GESTURE_WINDOW,
    DOMAIN,
)
from .discovery import (  # noqa: F401 -- Phase 4, aktuell nicht verdrahtet (zu langsam/zu wenig Treffer)
    DiscoveryCandidate,
    async_suggest_pairs,
)
from .profiles import get_profile_for_entity

_MANUAL_CHOICE = "__manual__"


def _advanced_settings_schema() -> vol.Schema:
    """Erkennung von 2x Ein-Schalten + optionale Geraete-Event-Entity."""
    return vol.Schema(
        {
            vol.Required(CONF_GESTURE_ENABLED, default=DEFAULT_GESTURE_ENABLED): selector.BooleanSelector(),
            vol.Required(CONF_GESTURE_WINDOW, default=DEFAULT_GESTURE_WINDOW): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=10, step=0.5, unit_of_measurement="s")
            ),
            vol.Required(
                CONF_DOUBLE_PRESS_FULL_BRIGHTNESS,
                default=DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS,
            ): selector.BooleanSelector(),
            vol.Optional(CONF_BUTTON_EVENT_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="event")
            ),
        }
    )


def _full_schema() -> vol.Schema:
    """Ein Schema fuer Ersteinrichtung UND nachtraegliche Konfiguration.

    Damit ist es strukturell unmoeglich, dass eines der beiden Formulare ein
    Feld hat, das im anderen fehlt.
    """
    return vol.Schema(
        {
            vol.Required(CONF_NAME): selector.TextSelector(),
            vol.Required(CONF_RELAY_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["switch", "light"])
            ),
            vol.Required(CONF_LAMP_ENTITIES): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="light", multiple=True)
            ),
            vol.Required(
                CONF_ENSURE_LIGHT_ON, default=DEFAULT_ENSURE_LIGHT_ON
            ): selector.BooleanSelector(),
            vol.Required(CONF_SHOW_LAMPS, default=False): selector.BooleanSelector(),
            vol.Required(CONF_SHOW_RELAY, default=False): selector.BooleanSelector(),
            vol.Required(CONF_ADVANCED): section(
                _advanced_settings_schema(), SectionConfig(collapsed=True)
            ),
        }
    )


def _reset_threshold_warning(
    hass: Any, lamp_entity_ids: list[str], gesture_enabled: bool
) -> str:
    """Warnung bei niedriger Reset-Schwelle, falls die Presse-Erkennung aktiv ist.

    SPEC.md Abschnitt 5, "Hardware-Risiko": mehrfaches Power-Cycling kann bei
    manchen Modellen einen Werksreset ausloesen. Leerer String = nichts zu
    melden; dann entfaellt der Bestaetigungsschritt ganz.

    Solange `profiles.PROFILES` leer ist (SPEC.md Abschnitt 8, "nicht raten"),
    greift ueberall der konservative Default von 3 Zyklen und diese Warnung
    erscheint nie.
    """
    if not gesture_enabled:
        return ""

    warnings = []
    for lamp_entity_id in lamp_entity_ids:
        profile = get_profile_for_entity(hass, lamp_entity_id)
        if profile.reset_threshold <= 2:
            warnings.append(f"{lamp_entity_id} ({profile.reset_threshold} Zyklen)")
    if not warnings:
        return ""
    return (
        "Folgende Lampen haben laut hinterlegtem Profil eine niedrige "
        f"Reset-Schwelle: {', '.join(warnings)} — die Erkennung von 2x Ein-Schalten "
        "(siehe Erweiterte Einstellungen) kann dort einen Werksreset o.ae. ausloesen. "
        "Vor Nutzung pruefen oder die Erkennung deaktivieren."
    )


class GatedLightConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Gated Light."""

    VERSION = 3

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._advanced_options: dict[str, Any] = {}
        self._show_lamps = False
        self._show_relay = False
        self._ensure_light_on = DEFAULT_ENSURE_LIGHT_ON
        self._warning = ""
        self._candidates: list[DiscoveryCandidate] = []

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> GatedLightOptionsFlow:
        return GatedLightOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Einstieg: direkt manuell.

        Discovery (SPEC.md Abschnitt 7, Phase 4) ist testweise deaktiviert --
        in der Praxis zu langsam und zu wenig Treffer. Code bleibt drin
        (async_step_discovery unten, discovery.py), nur der Aufruf hier fehlt.
        """
        return await self.async_step_manual()

    async def async_step_discovery(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Vorschlaege aus discovery.py anzeigen -- Nutzer bestaetigt oder waehlt manuell."""
        options_by_key = {self._candidate_key(c): c for c in self._candidates}

        if user_input is not None:
            choice = user_input["candidate"]
            if choice == _MANUAL_CHOICE:
                return await self.async_step_manual()
            candidate = options_by_key[choice]
            return self._async_finish(
                {
                    CONF_NAME: f"Gated Light ({candidate.lamp_entity_id})",
                    CONF_RELAY_ENTITY: candidate.relay_entity_id,
                    CONF_LAMP_ENTITIES: [candidate.lamp_entity_id],
                },
                advanced_options={},
            )

        schema = vol.Schema(
            {
                vol.Required("candidate"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(
                                value=key, label=self._candidate_label(c)
                            )
                            for key, c in options_by_key.items()
                        ]
                        + [
                            selector.SelectOptionDict(
                                value=_MANUAL_CHOICE, label="Manuell auswaehlen"
                            )
                        ]
                    )
                )
            }
        )
        return self.async_show_form(step_id="discovery", data_schema=schema)

    @staticmethod
    def _candidate_key(candidate: DiscoveryCandidate) -> str:
        return f"{candidate.relay_entity_id}|{candidate.lamp_entity_id}"

    @staticmethod
    def _candidate_label(candidate: DiscoveryCandidate) -> str:
        parts = [f"{candidate.relay_entity_id} + {candidate.lamp_entity_id}"]
        if candidate.area_name:
            parts.append(f"Area: {candidate.area_name}")
        if candidate.correlation_score is not None:
            parts.append(f"Korrelation: {candidate.correlation_score:.0%}")
        parts.append(f"Score: {candidate.score:.0%}")
        return " — ".join(parts)

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Relais und Lampe(n) von Hand auswaehlen (SPEC.md Abschnitt 3, Schritt 1)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            advanced = user_input.pop(CONF_ADVANCED)
            show_lamps = user_input.pop(CONF_SHOW_LAMPS)
            show_relay = user_input.pop(CONF_SHOW_RELAY)
            ensure_light_on = user_input.pop(CONF_ENSURE_LIGHT_ON, DEFAULT_ENSURE_LIGHT_ON)
            if user_input[CONF_RELAY_ENTITY] in user_input[CONF_LAMP_ENTITIES]:
                errors["base"] = "same_entity"
            else:
                self._show_lamps = show_lamps
                self._show_relay = show_relay
                self._ensure_light_on = ensure_light_on
                return self._async_finish(user_input, advanced_options=advanced)

        return self.async_show_form(
            step_id="manual", data_schema=_full_schema(), errors=errors
        )

    def _async_finish(
        self, data: dict[str, Any], *, advanced_options: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Entry anlegen -- mit Zwischenschritt nur, wenn es zu warnen gibt."""
        self._data = data
        self._advanced_options = advanced_options
        self._warning = _reset_threshold_warning(
            self.hass,
            data[CONF_LAMP_ENTITIES],
            advanced_options.get(CONF_GESTURE_ENABLED, DEFAULT_GESTURE_ENABLED),
        )
        if self._warning:
            return self.async_show_form(
                step_id="confirm",
                data_schema=vol.Schema({}),
                description_placeholders={"result": self._warning},
            )
        return self._async_create_entry()

    def _async_create_entry(self) -> config_entries.ConfigFlowResult:
        return self.async_create_entry(
            title=self._data[CONF_NAME],
            data=self._data,
            options={
                CONF_ADVANCED: self._advanced_options,
                CONF_SHOW_LAMPS: self._show_lamps,
                CONF_SHOW_RELAY: self._show_relay,
                CONF_ENSURE_LIGHT_ON: self._ensure_light_on,
            },
        )

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Warnung bestaetigen, bevor der Entry angelegt wird."""
        if user_input is not None:
            return self._async_create_entry()

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"result": self._warning},
        )


class GatedLightOptionsFlow(config_entries.OptionsFlow):
    """Nachtraegliche Konfiguration -- dieselben Felder wie beim Ersteinrichten.

    Relais/Lampen tauschbar/ergaenzbar, Anzeige-Toggles, der Nachlauf-Schalter
    und die Erweiterten Einstellungen aenderbar. Da nichts mehr an der Hardware
    geprueft oder geschrieben wird, ist der Zwischenschritt nur noch fuer eine
    tatsaechliche Warnung da.
    """

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}
        self._warning = ""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            if user_input[CONF_RELAY_ENTITY] in user_input[CONF_LAMP_ENTITIES]:
                errors["base"] = "same_entity"
            else:
                self._pending = user_input
                advanced = user_input[CONF_ADVANCED]
                self._warning = _reset_threshold_warning(
                    self.hass,
                    user_input[CONF_LAMP_ENTITIES],
                    advanced.get(CONF_GESTURE_ENABLED, DEFAULT_GESTURE_ENABLED),
                )
                if self._warning:
                    return await self.async_step_confirm()
                return self._finalize()

        combined = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(_full_schema(), combined),
            errors=errors,
        )

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self._finalize()

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"result": self._warning},
        )

    def _finalize(self) -> config_entries.ConfigFlowResult:
        pending = dict(self._pending)
        advanced = pending.pop(CONF_ADVANCED)
        show_lamps = pending.pop(CONF_SHOW_LAMPS)
        show_relay = pending.pop(CONF_SHOW_RELAY)
        ensure_light_on = pending.pop(CONF_ENSURE_LIGHT_ON, DEFAULT_ENSURE_LIGHT_ON)

        self.hass.config_entries.async_update_entry(
            self.config_entry, data=pending, title=pending[CONF_NAME]
        )
        return self.async_create_entry(
            data={
                CONF_ADVANCED: advanced,
                CONF_SHOW_LAMPS: show_lamps,
                CONF_SHOW_RELAY: show_relay,
                CONF_ENSURE_LIGHT_ON: ensure_light_on,
            }
        )
