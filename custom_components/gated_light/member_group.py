"""Mitgliederliste an der kombinierten Entity (SPEC.md Abschnitt 5b).

Statt eigener Proxy-Entities meldet die kombinierte Entity Relais und Lampen als
Gruppenmitglieder. Das Frontend rendert sie dann direkt im Steuerungs-Dialog
unter dem Dimmer -- ein Tile pro Mitglied, Lampen mit Helligkeits-Slider,
Relais mit Toggle. Kostet keine einzige zusaetzliche Entity.

Warum eine eigene `Group`-Subklasse und nicht `helpers.group.GenericGroup`:
`helpers/group.py::expand_entity_ids` ersetzt eine GenericGroup-Entity bei jedem
Entity-Service-Call durch ihre Mitglieder (Pfad: `helpers/target.py`
`async_extract_referenced_entity_ids` -> `helpers/service.py`
`_get_permissible_entity_candidates`). Ein `light.turn_on` auf die
gated_light-Entity wuerde damit direkt auf Relais und Lampe umgeschrieben --
unsere Entity saehe den Aufruf nie und der gesamte Relais-vor-Lampe-Ablauf
(SPEC.md Abschnitt 2) waere umgangen. HA's eigene `group.light`-Plattform setzt
aus demselben Grund kein `Group`-Objekt. Die Expansion prueft ausdruecklich auf
`isinstance(entity.group, GenericGroup)`, deshalb ist eine direkte
`Group`-Subklasse davon nicht betroffen -- der `group_entities`-Capability, den
das Frontend liest, wird trotzdem geschrieben (`helpers/entity.py`, Zweig
`if self.__group is not None`).

Die Datei darf nicht `group.py` heissen: Das ist ein reservierter Plattformname,
HAs `group`-Integration laedt sie dann beim Start und sucht darin
`async_describe_on_off_states` (Fehler im Log).
"""

from __future__ import annotations

from collections.abc import Iterable

from homeassistant.helpers.entity import Entity
from homeassistant.helpers.group import Group


class MemberGroup(Group):
    """Mitglieder per Entity-ID, ohne Expansion bei Service-Calls."""

    def __init__(self, entity: Entity, member_entity_ids: Iterable[str]) -> None:
        super().__init__(entity)
        self._member_entity_ids = list(member_entity_ids)

    @property
    def member_entity_ids(self) -> list[str]:
        """Die im Steuerungs-Dialog gezeigten Mitglieder."""
        return list(self._member_entity_ids)
