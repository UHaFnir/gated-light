"""Constants for the Gated Light integration."""

DOMAIN = "gated_light"

PLATFORMS = ["light", "event"]

# Bus-Event, das jede erkannte Presse feuert -- traegt die device_id des
# gated_light-Geraets. Grundlage fuer device_trigger.py (Automatisierung ueber
# "Geraet", ohne Entity) und logbook.py (Eintrag im Geraete-Logbuch).
EVENT_GATED_LIGHT_PRESS = "gated_light.press"
ATTR_EVENT_TYPE = "type"

CONF_NAME = "name"
CONF_RELAY_ENTITY = "relay_entity_id"
CONF_LAMP_ENTITIES = "lamp_entity_ids"

# Der einzige Eingriff ins Startverhalten (SPEC.md Abschnitt 1): bleibt die
# Lampe nach dem Einschalten des Relais aus, wird sie eingeschaltet -- ohne
# Parameter, die Birne entscheidet ueber Helligkeit und Farbe. Deckt genau die
# Luecke ab, in der jemand den Netzschalter drueckt und trotzdem dunkel bleibt.
# Abschaltbar fuer Leute, die ihr Power-On-Verhalten komplett selbst steuern.
CONF_ENSURE_LIGHT_ON = "ensure_light_on"
DEFAULT_ENSURE_LIGHT_ON = True

# 2x Ein-Schalten als bewusste Geste: volle Helligkeit statt des einfachen
# Fallbacks (SPEC.md Abschnitt 5). Aus -> zweite Flanke verhaelt sich wie die
# erste.
CONF_DOUBLE_PRESS_FULL_BRIGHTNESS = "double_press_full_brightness"
DEFAULT_DOUBLE_PRESS_FULL_BRIGHTNESS = True
FULL_BRIGHTNESS = 255

# Erweiterte Einstellungen: Erkennung von 2x Ein-Schalten (frueher "Power-On-
# Geste"). Liegen als eigene Sektion sowohl im initialen Setup als auch im
# OptionsFlow -- per OptionsFlow jederzeit nachtraeglich aenderbar.
CONF_ADVANCED = "advanced"
CONF_GESTURE_ENABLED = "gesture_enabled"
CONF_GESTURE_WINDOW = "gesture_window"
# Optionale Geraete-Event-Entity (z.B. Shelly Input-Button) als alternative
# Presse-Quelle. Zaehlweise variiert je Geraet/Firmware-Modus -- daher bewusst
# nicht der Default, siehe config_flow.py Beschreibungstext.
CONF_BUTTON_EVENT_ENTITY = "button_event_entity_id"

# Gruppenansicht (SPEC.md Abschnitt 5b): Lampen/Relais als Mitgliederliste an
# der kombinierten Entity einblenden -- das Frontend zeigt sie dann im
# Steuerungs-Dialog unter dem Dimmer, wie bei HA-Gruppen. Siehe member_group.py.
# Voraussetzung: die Mitglieder duerfen im Entity-Registry nicht versteckt
# sein, sonst filtert das Frontend sie weg (docs/NOTES.md).
CONF_SHOW_RELAY = "show_relay"
CONF_SHOW_LAMPS = "show_lamps"

# Grace-Period: wie lange eine Lampe nach Relais-"on" als bootend statt als
# defekt gilt. Aus Beobachtung langsam bootender WLAN-Lampen, siehe SPEC.md
# Abschnitt 2 und 8 (Offene Punkte).
DEFAULT_AVAILABILITY_GRACE_PERIOD = 12  # Sekunden

# Fenster für die Presse-Erkennung. Untergrenze durch Hardware bestimmt: die
# Lampe muss zwischen den Flanken wirklich stromlos gewesen sein.
DEFAULT_GESTURE_WINDOW = 2.5  # Sekunden
DEFAULT_GESTURE_ENABLED = True

# Nachlauf nach einem eigenen Service-Call, waehrend dem Zustandswechsel nicht
# als Geste zaehlen (SPEC.md Abschnitt 5, "Eigene Befehle ausblenden").
OWN_COMMAND_SUPPRESSION_SECONDS = 1.0

# Sekundaerer Detektor (Verfuegbarkeit statt Relais-State, siehe Abschnitt 5,
# "Messpunkte") braucht ein groesseres Fenster als der primaere, da er traeger ist.
AVAILABILITY_GESTURE_WINDOW_MULTIPLIER = 2.0

# Presse-Ereignisse. Ersetzt die fruehere Zaehlstufen-Option (2x/3x, "das
# kapiert niemand") -- die eigene Erkennung liefert nur noch press/double_press,
# long_press kommt ausschliesslich ueber eine angebundene Geraete-Event-Entity.
# virtual_* stammen aus turn_on-Calls auf die gated_light-Entity selbst (ueber
# HA ausgeloest, nicht durch physisches Schalten).
EVENT_TYPE_PRESS = "press"
EVENT_TYPE_DOUBLE_PRESS = "double_press"
EVENT_TYPE_LONG_PRESS = "long_press"
EVENT_TYPE_VIRTUAL_PRESS = "virtual_press"
EVENT_TYPE_VIRTUAL_DOUBLE_PRESS = "virtual_double_press"

GESTURE_EVENT_TYPES = (
    EVENT_TYPE_PRESS,
    EVENT_TYPE_DOUBLE_PRESS,
    EVENT_TYPE_LONG_PRESS,
    EVENT_TYPE_VIRTUAL_PRESS,
    EVENT_TYPE_VIRTUAL_DOUBLE_PRESS,
)

# Mapping von Fremd-event_type-Strings (Geraete-Event-Entity) auf unsere
# Presse-Typen. Substring-Match, konservativ -- Werte mit einer Zaehlstufe
# jenseits von 2x ("triple_push" o.ae.) werden verworfen statt geraten (siehe
# SPEC.md Abschnitt 8); alles andere Unbekannte faellt auf press zurueck, wie
# ein einfacher Klick.
_FOREIGN_EVENT_TYPE_DROP_KEYWORDS = ("triple", "quadruple")
_FOREIGN_EVENT_TYPE_KEYWORDS = (
    ("long", EVENT_TYPE_LONG_PRESS),
    ("double", EVENT_TYPE_DOUBLE_PRESS),
)


def map_foreign_event_type(raw: str) -> str | None:
    """Ordnet einen event_type einer Geraete-Event-Entity unserem Schema zu.

    None, wenn der Wert eine hoehere Zaehlstufe als 2x andeutet (z.B.
    "triple_push") -- wird dann verworfen statt geraten.
    """
    lowered = raw.lower()
    if any(keyword in lowered for keyword in _FOREIGN_EVENT_TYPE_DROP_KEYWORDS):
        return None
    for keyword, mapped in _FOREIGN_EVENT_TYPE_KEYWORDS:
        if keyword in lowered:
            return mapped
    return EVENT_TYPE_PRESS
