"""Farb-/Helligkeits-Properties der kombinierten Entity.

Reicht die Werte der primaeren Lampe 1:1 durch (Quelle: Coordinator), damit
Farbtemperatur, RGB und Effekte nicht verloren gehen -- SPEC.md Abschnitt 2,
"Durchgereichte Fähigkeiten". Bewusst als eigenes Modul, damit light.py nur den
Relais-vor-Lampe-Ablauf enthaelt.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ColorMode, LightEntityFeature

_COLOR_MODE_VALUES = frozenset(ColorMode)


class ColorPassthroughMixin:
    """Erwartet eine Methode `_get_attr(name)` in der Subklasse."""

    def _get_attr(self, name: str) -> Any:
        raise NotImplementedError

    @property
    def supported_color_modes(self) -> set[ColorMode] | None:
        modes = self._get_attr("supported_color_modes")
        if not modes:
            return {ColorMode.ONOFF}
        # Aus dem Live-Zustand kommen ColorMode-Member, aus einem
        # wiederhergestellten Zustand (RestoreEntity, siehe light.py) reine
        # Strings -- beides hier auf ColorMode normalisieren. Unbekannte Werte
        # (fremde Lampe, neuere HA-Version) fliegen raus, statt den State-Write
        # der ganzen Entity scheitern zu lassen.
        known = {ColorMode(mode) for mode in modes if mode in _COLOR_MODE_VALUES}
        return known or {ColorMode.ONOFF}

    @property
    def color_mode(self) -> ColorMode | None:
        # HA verlangt einen color_mode aus supported_color_modes, sobald
        # is_on True ist. Manche Lampen (z.B. WiZ) liefern color_mode=None,
        # solange sie aus sind -- ONOFF waere dann kein gueltiges Mitglied
        # von supported_color_modes und HA lehnt den State-Write ab. Also
        # auf einen tatsaechlich unterstuetzten Modus zurueckfallen.
        mode = self._get_attr("color_mode")
        modes = self.supported_color_modes or {ColorMode.ONOFF}
        if mode in _COLOR_MODE_VALUES and ColorMode(mode) in modes:
            return ColorMode(mode)
        return next(iter(modes))

    @property
    def brightness(self) -> int | None:
        return self._get_attr("brightness")

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._get_attr("color_temp_kelvin")

    @property
    def min_color_temp_kelvin(self) -> int | None:
        return self._get_attr("min_color_temp_kelvin")

    @property
    def max_color_temp_kelvin(self) -> int | None:
        return self._get_attr("max_color_temp_kelvin")

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return self._get_attr("rgb_color")

    @property
    def rgbw_color(self) -> tuple[int, int, int, int] | None:
        return self._get_attr("rgbw_color")

    @property
    def rgbww_color(self) -> tuple[int, int, int, int, int] | None:
        return self._get_attr("rgbww_color")

    @property
    def xy_color(self) -> tuple[float, float] | None:
        return self._get_attr("xy_color")

    @property
    def hs_color(self) -> tuple[float, float] | None:
        return self._get_attr("hs_color")

    @property
    def effect_list(self) -> list[str] | None:
        return self._get_attr("effect_list")

    @property
    def effect(self) -> str | None:
        return self._get_attr("effect")

    @property
    def supported_features(self) -> LightEntityFeature:
        return LightEntityFeature(self._get_attr("supported_features") or 0)
