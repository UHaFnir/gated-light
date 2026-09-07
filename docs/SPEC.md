# `gated_light` — Umsetzungsspezifikation

Custom Integration für Home Assistant. Fasst ein Relais (in der Stromzufuhr) und eine
smarte Lampe zu einer einzigen Light-Entity zusammen.

Diese Datei ist die Arbeitsgrundlage. Abschnitt „Offene Punkte" enthält Werte, die
**nicht** aus dem Kopf geschrieben werden dürfen, sondern an echter Hardware zu
verifizieren sind.

---

## 1. Leitprinzip

**Die Integration fasst die Konfiguration fremder Hardware nicht an. Sie schließt genau
die eine Lücke, in der die Hardware etwas tut, das niemand gewollt haben kann: jemand
schaltet ein und es bleibt dunkel.**

Das Startverhalten einer Lampe (`power_on_behavior`: `off` / `on` / `previous`) ist eine
Entscheidung des Nutzers, keine Fehlkonfiguration. Wer `on` mit fester Helligkeit
eingestellt hat, will um 17 Uhr helles Licht und nicht das Gedimmte von gestern Nacht;
wer `previous` will, kann das an jeder Lampe selbst einstellen. Beides zu überschreiben
ist Bevormundung — die Integration hilft dort aus, wo Home Assistant an eine Grenze
stößt, und sonst nirgends.

Die Lücke: Steht eine Lampe auf `off`, bleibt der Raum nach dem Druck auf den
Netzschalter dunkel. Home Assistant ist an dieser Schaltung gar nicht beteiligt, kann es
also nicht verhindern. Genau dafür gibt es den **Nachlauf** (`coordinator.py`,
`_async_powerup_followup`): nach jeder `off → on`-Flanke am Relais wird abgewartet, bis
sich die Lampe meldet — kommt sie **aus** hoch, wird sie eingeschaltet, und zwar **ohne
Parameter**. Über Helligkeit und Farbe entscheidet die Birne. Kommt sie **an** hoch, hat
sie ein konfiguriertes Startverhalten und wird nicht angefasst.

Abschaltbar über die Option `ensure_light_on`, für Leute, die ihr Startverhalten
vollständig selbst steuern wollen.

**Verworfen: der Probe.** Bis 2026-09-06 suchte `probe.py` beim Setup die
`power_on_behavior`-Select-Entity der Lampe und schrieb dort `previous` hinein. Zur
Laufzeit hatte das Ergebnis genau einen Effekt — eine Abkürzung, die den
Verfügbarkeits-Check übersprang und damit ausgerechnet die Absicherung entfernte, die ein
ausbleibendes Einschalten aufgefangen hätte. Bei einem `turn_on` **mit** Parametern war
es ohnehin wirkungslos. Der Preis dafür war ein Schreibzugriff in fremde Hardware. Die
verifizierten Zigbee2MQTT-Messwerte stehen weiterhin in `docs/NOTES.md`, falls das Thema
je wiederkommt.

Zweites Prinzip: **Es werden keine künstlichen Power-Zyklen erzeugt.** Power-Cycling ist
bei Leuchtmitteln keine idempotente Operation (Werksreset, WizClick, CCT-Umschaltung).

---

## 2. Verhaltensmodell

| Aktion | Verhalten |
|---|---|
| `turn_on` ohne Parameter, Relais aus | Relais an — und der Service-Call ist fertig. Den Rest erledigt der Nachlauf auf der Relais-Flanke (Abschnitt 1) im Hintergrund. |
| `off → on`-Flanke am Relais, von wem auch immer ausgelöst | Nachlauf: auf die Lampe warten, dann **nur** eingreifen, wenn sie aus hochkam (`light.turn_on` ohne Parameter). Der einzige Weg, auf den Netzschalter an der Wand zu reagieren. |
| `turn_on` ohne Parameter, Relais bereits an | Kein Relais-Befehl. Ist die Lampe verfügbar und aus, wird sie eingeschaltet — das Relais allein sagt nichts über den tatsächlichen Lampenzustand aus (siehe Zustandsabbildung). |
| `turn_off` | Relais aus. Kein Soft-Off, kein Settle-Delay. |
| `turn_on`/Attributänderung bei bereits eingeschaltetem Relais | Direkt an die Lampe durchgereicht. |
| `turn_on` mit `brightness`/`color_temp` bei ausgeschaltetem Relais | **Einziger** Pfad, der selbst wartet: Relais an → auf Lampe warten → Parameter setzen. Explizite Parameter müssen ankommen, deshalb blockiert dieser Call. Der Nachlauf hält so lange still. |

Wichtig: `turn_off` trennt wirklich den Strom. Wer ein Relais verbaut hat, will dass es
schaltet. Soft-Off ist **kein** Default (optional konfigurierbar, aber aus).

### Zustandsabbildung nach außen

| Relais | Lampe | Gemeldeter Zustand |
|---|---|---|
| `off` | (egal) | `off` — **nicht** `unavailable` |
| `on` | noch nicht verfügbar (< Grace-Period) | `on`, mit erwartetem Zielzustand, damit die UI nicht flackert |
| `on` | verfügbar | Zustand der Lampe, 1:1 durchgereicht — **die Lampe schlägt den Relaiszustand** (z.B. Lampe separat ausgeschaltet → gated_light zeigt `off`, obwohl das Relais an ist) |
| `on` | dauerhaft weg (> Grace-Period) | `on` — **die Entity bleibt verfügbar**, siehe unten |
| `unavailable` | (egal) | `unavailable` |

**Die kombinierte Entity wird nie wegen der Lampe `unavailable`.** Sie ist die einzige
sichtbare Entity des Geräts; verschwindet sie, bleibt zum Bedienen nur noch das nackte
Relais übrig — genau der Zustand, den diese Integration verhindern soll. Nur ein
`unavailable` **Relais** macht sie unavailable. Die dauerhaft fehlende Lampe bleibt als
Diagnose-Signal erhalten (`coordinator.lamp_permanently_unavailable`, Diagnostics).

Grace-Period als Konstante mit großzügigem Default (Größenordnung 10–15 s), damit
langsam bootende WLAN-Lampen nicht fälschlich als defekt gelten.

### Durchgereichte Fähigkeiten

`supported_color_modes`, `color_mode`, `min_color_temp_kelvin`, `max_color_temp_kelvin`,
`effect_list`, `supported_features` — alles von der echten Lampe übernehmen, damit
Farbtemperatur, RGB und Effekte nicht verloren gehen.

**Harte Anforderung: die Entity ist immer ein dimmbares Licht, wenn die Lampe eines ist —
auch wenn die Lampe stromlos, offline oder noch nie geladen war.** Ein Rückfall auf
`ONOFF` macht aus dem Licht im Frontend einen Schalter und ist deshalb nur zulässig, wenn
*keine* der folgenden Quellen etwas weiß. Rangfolge (`coordinator.get_attribute`):

1. **Der State der Lampe — auch ein `unavailable`.** HA lässt Capability-Attribute
   (`supported_color_modes`, `min`/`max_color_temp_kelvin`, `effect_list`,
   `supported_features`) unabhängig von der Verfügbarkeit an der Entity stehen
   (`helpers/entity.py`, geschrieben *vor* der Verfügbarkeitsprüfung); eine noch nicht
   geladene Entity bekommt sie als `restored`-State aus dem Entity-Registry.
2. **Der Entity-Registry-Eintrag der Lampe** (`capabilities` + `supported_features`) —
   dauerhaft, existiert auch ohne jeden State.
3. Der zuletzt live gesehene Wert, über Neustarts hinweg (die Entity ist `RestoreEntity`,
   `async_restore_lamp_attrs`). Trägt vor allem die dynamischen Werte — Helligkeit,
   Farbe, Effekt —, die sonst nirgends stehen, solange die Lampe aus ist.

---

## 3. Setup-Ablauf (Config Flow)

1. Name (frei wählbar, wird der Entry-Titel), ein Entity-Selektor für das Relais
   (`switch`/`light`) sowie ein **mehrfach wählbarer** Entity-Selektor für die
   Lampe(n) — ein Relais kann mehrere Lampen gleichzeitig schalten (siehe
   Abschnitt 5b). Die zuerst gewählte Lampe ist „primär" und bestimmt die nach
   außen gezeigten Attribute (Helligkeit/Farbe/Farbtemperatur) der kombinierten
   Entity; Befehle gehen an alle konfigurierten Lampen.
   Discovery-Vorschlag (Phase 4, `discovery.py`) existiert im Code, ist aber per
   Default deaktiviert (siehe „Offene Punkte" unten) — der Einstieg geht direkt
   in die manuelle Auswahl.
2. Schalter „Licht einschalten, wenn die Lampe aus bleibt" (`ensure_light_on`,
   Default an) — der Nachlauf aus Abschnitt 1. Gilt einheitlich für alle
   konfigurierten Lampen.
3. **Erweiterte Einstellungen** (eigene, standardmäßig eingeklappte Sektion im
   selben Formular): Erkennung von 2x Ein-Schalten an/aus, Fensterlänge, „2x
   Ein-Schalten schaltet auf volle Helligkeit" sowie optional eine
   Geräte-Event-Entity als Presse-Quelle (Abschnitt 5). Dieselbe Sektion ist
   danach jederzeit über den OptionsFlow änderbar.
4. Modell-Lookup in `profiles.py` für den Zyklus-Schutz (bezogen auf die primäre
   Lampe — der Zyklus-Schutz gilt dem Relais, nicht einzelnen Lampen). Bei
   Modellen mit niedriger Reset-Schwelle Warnung anzeigen, falls die Erkennung
   von 2x Ein-Schalten (Abschnitt 5) aktiviert ist. **Nur** dafür gibt es noch
   einen Bestätigungsschritt (`async_step_confirm`); gibt es nichts zu warnen —
   der Normalfall, `PROFILES` ist leer — wird der Entry direkt angelegt.

Der Flow schreibt **nichts** in fremde Hardware und liest nichts aus ihr aus. Im
Config Entry landen ausschließlich Name, Relais und Lampen; alles Weitere sind
Optionen.

### Nachträgliche Konfigurierbarkeit

**Ein** OptionsFlow (erreichbar über das normale Zahnrad-Icon), **eine** Schema-
Funktion (`_full_schema()` in `config_flow.py`), geteilt mit der Ersteinrichtung.
Damit ist strukturell ausgeschlossen, dass die beiden Formulare je auseinanderlaufen
— jedes Feld aus der Ersteinrichtung ist zwangsläufig auch nachträglich änderbar
und umgekehrt. Relais und Lampe(n) sind darüber tauschbar/ergänzbar; da nichts an
der Hardware geprüft oder geschrieben wird, kostet ein Lampentausch keinen
Zwischenschritt mehr. Ein früherer Versuch mit einem separaten, zusätzlichen
`async_step_reconfigure`-Flow (mit einem *anderen* Feld-Set als der OptionsFlow)
wurde wieder verworfen — genau die Asymmetrie, die die obige Regel verhindern soll.

## 4. Zyklus-Schutz

Minimal gehalten: **eine** Mindest-Aus-Dauer pro Modell aus `profiles.py`, konservativer
Default für Unbekanntes.

Greift **nur**, wenn innerhalb weniger Sekunden nach einem Aus wieder eingeschaltet wird.
Im Normalbetrieb (Licht bleibt Minuten bis Stunden an) ist der Code nie aktiv. Zweck ist
ausschließlich, eine Amok laufende Automation davon abzuhalten, WizClick, Werksreset oder
CCT-Umschaltung auszulösen.

Ausdrücklich **nicht** enthalten: `min_on`, Zyklusbudget, gleitendes Zeitfenster. War
überkonstruiert und hätte im Alltag Verzögerungen erzeugt.

Der Schutz gilt **nur für Befehle, die die Integration selbst absetzt.** Extern
beobachtete Zyklen (Wandschalter) werden nie blockiert, nur ausgewertet — siehe nächster
Abschnitt.

---

## 5. Erkennung von 2x Ein-Schalten

Erkennt mehrfaches Einschalten in kurzer Folge als bewusste Nutzereingabe, z.B. um eine
Adaptive-Lighting-Automation zu überschreiben. Hieß früher „Power-On-Geste" — umbenannt,
weil der Fachbegriff niemandem etwas sagte. Die frühere konfigurierbare Zählstufe (2x/3x)
ist bewusst wieder entfernt worden („das kapiert niemand") — die **eigene** Erkennung
liefert nur noch `press`/`double_press`, mehr als 2x wird nicht unterschieden.

### Messpunkte

**Primär — Relais-State.** Normalfall: Shelly o.ä. in der Decke, dauerhaft versorgt,
Wandtaster am Eingang. `async_track_state_change_event` auf die Relais-Entity, `off → on`-
Flanken auswerten. Schnell und präzise.

**Sekundär — Verfügbarkeit.** Dummer Schalter *vor* dem Relais: Das Relais startet selbst
neu, sichtbar ist nur `unavailable → verfügbar`. Funktioniert, ist aber träger. Eigener
Detektor mit größerem Fenster.

**Optional — Geräte-Event-Entity.** Manche Relais/Taster (z.B. Shelly im Taster-Modus)
melden Tastendrücke bereits selbst als `event`-Entity (`event_type` wie `single_push`/
`double_push`/`long_push`). Wird eine solche Entity in den Erweiterten Einstellungen
angebunden, mappt `const.map_foreign_event_type()` deren `event_type` konservativ auf
unser Schema (`"long"` → `long_press`, `"double"` → `double_press`, alles mit einer
höheren Zählstufe wie `"triple"` wird verworfen statt geraten, alles andere fällt auf
`press` zurück) und feuert **sofort** — kein eigenes Zeitfenster nötig, das Gerät hat
schon gezählt. Läuft **parallel** zur eigenen Relais-Erkennung, nicht exklusiv.

**Bewusst nicht die Empfehlung/Default:** Die Zählweise variiert stark zwischen
Geräten/Firmware-Modi — ein Relais im Taster-Modus kann „2x Ein-Schalten" bereits als
3-fach-Klick zählen. Config-Flow-Text weist entsprechend darauf hin, das nur zu setzen,
wenn man die Zählweise des eigenen Geräts kennt.

### Eigene Befehle ausblenden

Kritisch: Zustandswechsel aus eigenen Service-Calls dürfen nicht mitzählen, sonst löst
jede schnell schaltende Automation die Erkennung aus. Flag im Koordinator, das für die
Dauer des eigenen Befehls plus kurzem Nachlauf gesetzt ist. Gilt nur für die physischen
Detektoren (Relais-Flanken) — die virtuelle Erkennung (siehe unten) *ist* ja gerade der
eigene Call.

### Erkennung

`deque` mit Zeitstempeln der `on`-Flanken. Kommt innerhalb des Fensters keine weitere
Flanke, wird die Sequenz ausgewertet und der Zähler zurückgesetzt: 1 Flanke → `press`,
≥2 Flanken → `double_press`. Die Erkennung feuert damit **immer** nach Ablauf des
Fensters, nicht mehr nur ab dem zweiten Tastendruck.

Fenster: 2–3 s Default, in den Erweiterten Einstellungen bereits beim Setup einstellbar
(und danach über den OptionsFlow). Untergrenze bestimmt die Hardware — zwischen den
Flanken muss die Lampe wirklich stromlos gewesen sein, sonst registriert sie den Zyklus
gar nicht.

### Virtuelle Presses

Jeder parameterlose `turn_on`/`toggle`-Call auf die gated_light-Entity **selbst**
(Dashboard-Tap, Automation, Skript, Assist) — unabhängig vom Relais-Zustand zum
Zeitpunkt des Calls — zählt als virtuelle Flanke. Eigene Deque, gleiche Fenster-Logik,
komplett getrennt von den physischen Detektoren; Ausgänge `virtual_press`/
`virtual_double_press`. Ein Call *mit* `brightness`/`color_temp` ist kein Einschalt-Tap
und zählt nicht.

### Eingebaute Aktion: volle Helligkeit

2x Ein-Schalten am Netzschalter ist eine **bewusste** Geste — im Unterschied zum
schlichten Einschalten, bei dem das konfigurierte Startverhalten der Lampe gilt.
Deshalb ist das die einzige Stelle, an der die Integration eine Helligkeit von
sich aus setzt: `light.turn_on` mit `brightness: 255`, unabhängig davon, ob die
Lampe an oder aus hochkam. Abschaltbar (`double_press_full_brightness`); dann
verhält sich die zweite Presse wie die erste.

Ablauf im Coordinator: Die zweite Flanke innerhalb des Fensters verwirft den
einfachen Nachlauf (`_async_schedule_powerup_followup` sieht mehr als eine Flanke
in der Deque und bricht ab). Erst wenn das Fenster geschlossen ist und die Geste
als `double_press` feststeht, startet `_async_maybe_fire_gesture` den Ersatz.
Das kostet die Fensterlänge an Verzögerung — hinnehmbar, weil die Alternative
wäre, zweimal an derselben Lampe zu drehen.

Ein **virtueller** Doppel-Tipp (Dashboard, zwei `turn_on`-Calls) löst das
bewusst **nicht** aus: das ist keine Geste, sondern Ungeduld.

### Hardware-Risiko

2 Zyklen sind fast überall unkritisch, 3 wird grenzwertig. Deshalb bleibt die eigene
Erkennung hart auf 2x begrenzt (siehe oben) und bei Modellen mit bekannt niedriger
Reset-Schwelle erscheint eine Warnung im Config Flow.

**WiZ-Sonderfall:** Dort *macht* der zweite Power-On bereits etwas — WizClick setzt ein
eigenes Preset. Die eigene Override-Logik läuft dagegen an. Wenn am Gerät deaktivierbar,
das tun; sonst den Override-Zustand an das anpassen, was die Lampe ohnehin einstellt. Im
Config Flow entsprechend hinweisen, wenn die Lampe als WiZ erkannt wird.

### Ausgänge

Nur ein *Ereignis*, kein zusätzlicher Zustand — und primär **am Gerät statt an einer
Entity**, damit die Integration nicht durch Zusatz-Entities wächst. Typen überall gleich:
`press`, `double_press`, `long_press`, `virtual_press`, `virtual_double_press`.

1. **Geräte-Trigger** (`device_trigger.py`) — der Hauptweg. Im Automatik-Editor unter
   „Gerät" auswählbar, ohne dass dafür eine Entity existieren muss. Baut auf dem
   Bus-Event `gated_light.press` auf, das `__init__.py` mit der `device_id` feuert.
2. **Geräte-Logbuch** (`logbook.py`) — beschreibt dasselbe Bus-Event in Alltagssprache.
   Weil das Event die `device_id` trägt, landet der Eintrag in der Logbuch-Karte der
   Geräteseite (die filtert nach `device_ids`). Ebenfalls ohne Entity.
3. **`EventEntity`** (Platform `event`) — bleibt, aber `entity_registry_visible_default
   = False`. Sie ist die einzige Quelle eines *Zustands* (Zeitstempel der letzten Presse)
   und damit das Einzige, was sich auf einer Karte oder in der Historie darstellen lässt.
   Wer das braucht, blendet sie in der Gerätesicht ein; alle anderen sehen sie nie.

Die frühere Regel „kein selbstgefeuertes Bus-Event — das findet niemand" gilt sinngemäß
weiter: das Bus-Event ist bewusst **kein** öffentliches Interface, sondern nur der
Unterbau für (1) und (2). Gefunden wird es über den Geräte-Trigger.

Alles drei hängt am selben Gerät wie die Light-Entity (siehe Abschnitt 6). Das Gerät wird
deshalb in `async_setup_entry` explizit angelegt (`device.py::async_ensure_device_id`) und
nicht erst implizit beim Anlegen der ersten Entity.

Bewusst **kein** eigener „Manual Override"-Zustands-Switch mehr (fiel in der ersten
Umsetzung an, war aber nie gewünscht — siehe „Bewusst nicht enthalten"). Wer einen
Zustand statt eines Triggers braucht (z.B. eine Automation, die nicht direkt auf den
Doppelklick reagiert, sondern zyklisch prüft), baut sich aus dem Event einen eigenen
`input_boolean`/Template-Helper mit Automation, statt dass die Integration das
vorwegnimmt.

### Anbindung Adaptive Lighting

Nicht nachbauen. `adaptive_lighting.set_manual_control` mit `manual_control: true` ist
genau der vorgesehene Mechanismus. Die Nutzer-Automation ist damit dreizeilig: Geräte-
Trigger „Wurde 2x hintereinander eingeschaltet", Aktion auf den Service. Als Beispiel in
die README, **nicht** fest verdrahten.

### Optionen (Erweiterte Einstellungen)

Erkennung an/aus · Fensterlänge · optionale Geräte-Event-Entity. Bereits im initialen
Setup als eigene, eingeklappte Sektion vorhanden; danach über den OptionsFlow änderbar.

---

## 5b. Mehrfach-Lampen & Gruppenansicht

Ein Relais schaltet in der Praxis manchmal mehrere Lampen gleichzeitig. Die Lampen-Auswahl
im Config Flow ist deshalb mehrfach wählbar (Abschnitt 3); Befehle gehen an alle
konfigurierten Lampen, die zuerst gewählte ist „primär" für die nach außen gezeigten
Attribute.

**Anzeige** (zwei unabhängige OptionsFlow-Toggles: „Lampen im Steuerungs-Dialog
zeigen" / „Relais im Steuerungs-Dialog zeigen", jederzeit änderbar): Die kombinierte
Entity meldet die **echten** Lampen- und Relais-Entities als Gruppenmitglieder
(`group.py::MemberGroup` an `Entity.group`). Das Frontend rendert sie im
More-Info-Dialog unter dem Dimmer als Tile-Karten — Lampen mit Helligkeits-Slider,
Relais mit Toggle. **Kostet keine einzige zusätzliche Entity.** Reihenfolge: Lampen
zuerst, Relais als Gatter darunter.

**Voraussetzung für jedes Mitglied: es darf im Entity-Registry nicht versteckt sein.**
Das Frontend filtert `hidden`-Entities aus der Mitgliederliste (zweimal, siehe
docs/NOTES.md). Praxisfall: wird ein Shelly-Kanal auf den Gerätetyp „Licht" umgestellt,
blendet Home Assistant die ursprüngliche `switch`-Entity aus — dann bleibt die Kachel
leer, obwohl der Toggle an ist. Die Integration greift dafür bewusst **nicht** in fremde
Registry-Einträge ein; das ist eine Einstellung des Nutzers am Quellgerät.

Zwei verworfene Alternativen, beide mit einem konkreten Defekt:

1. **Proxy-Entities** (je eine gespiegelte Entity pro Lampe und fürs Relais) —
   funktionierte, legte aber pro Anzeige-Toggle echte Zusatz-Entities an. Genau die
   Entity-Inflation, die dieses Projekt vermeiden will. Ersetzt durch die
   Mitgliederliste.
2. **`extra_state_attributes["entity_id"]`** (der Legacy-Weg von HA's eingebauten
   `group`-Plattformen) — ließ die kombinierte Entity im Frontend auf reinen Toggle
   (nur ONOFF, kein Dimmer) zurückfallen, sobald ein Anzeige-Toggle aktiv war.
   `group_entities` ist ein anderer Schlüssel und war davon nie betroffen; der
   Regressionstest `test_main_entity_is_dimmable_not_switch_when_show_lamps_enabled`
   hält das fest.

**Warum keine `helpers.group.GenericGroup`:** `helpers/group.py::expand_entity_ids`
ersetzt eine GenericGroup-Entity bei **jedem** Entity-Service-Call durch ihre
Mitglieder (`helpers/target.py` → `helpers/service.py::_get_permissible_entity_candidates`).
Ein `light.turn_on` auf die gated_light-Entity ginge damit direkt an Relais und Lampe,
unsere Entity sähe den Aufruf nie und der Relais-vor-Lampe-Ablauf (Abschnitt 2) wäre
umgangen. HA's eigene `group.light`-Plattform setzt aus demselben Grund kein
`Group`-Objekt. `MemberGroup` erbt deshalb direkt von `Group` — die Expansion prüft
ausdrücklich auf `isinstance(..., GenericGroup)`, der `group_entities`-Capability wird
aber trotzdem geschrieben. Festgehalten in
`test_turn_on_reaches_own_entity_despite_group_members`.

**Bekannte Grenze:** Template-`expand()` liest die Mitglieder aus
`attributes["entity_id"]` (`helpers/template/extensions/state.py`), nicht aus
`group_entities` — `expand('light.gated_light_x')` liefert also keine Mitglieder. Das
wäre nur über den unter (2) verworfenen Legacy-Weg zu haben; bei Bedarf erst an
echter Hardware gegenprüfen, ob der Dimmer-Defekt noch auftritt.

**Untergeräte am Geräte-Detail sind nicht möglich:** `via_device` setzt die Integration,
der das Gerät gehört (Shelly, WiZ). Ein `async_update_device` von außen würde bei deren
nächstem Setup überschrieben. Die Geräteseite bleibt flach — das Zielbild entsteht
ausschließlich im Steuerungs-Dialog.

## 6. Dateistruktur

```
custom_components/gated_light/
├── manifest.json           # integration_type: "helper", config_flow: true
├── __init__.py             # Setup/Unload, Platform-Forwarding
├── const.py
├── config_flow.py          # Setup + OptionsFlow
├── coordinator.py          # State-Mapping, Zyklus-Schutz, Presse-Erkennung, Nachlauf
├── light.py                # LightEntity-Wrapper, meldet Mitglieder an Entity.group
├── light_passthrough.py    # Farb-/Helligkeits-Properties der kombinierten Entity
├── group.py                # MemberGroup: Mitglieder ohne Service-Call-Expansion
├── event.py                # Ausgeblendete EventEntity (nur Zeitstempel)
├── device_trigger.py       # Presse als Geräte-Trigger, ohne Entity
├── logbook.py              # Presse im Geräte-Logbuch, ohne Entity
├── device.py               # Gemeinsames DeviceInfo + device_id fürs Bus-Event
├── profiles.py              # Modell → Mindest-Aus-Dauer, Reset-Schwelle
├── diagnostics.py          # Konfiguration eines Entry
├── strings.json
└── translations/{en,de}.json
```

Zuletzt bekannte Fähigkeiten und Helligkeit der Lampe überleben den Neustart über
`RestoreEntity` (`light.py` → `coordinator.async_restore_lamp_attrs`), damit die UI direkt
nach dem HA-Start korrekt aussieht. Ein eigener `Store` ist dafür nicht nötig — und der
Nachlauf braucht ohnehin keinen gespeicherten Zustand, weil er ohne Parameter einschaltet.

---

## 7. Phasen

**Phase 0 — Erkundung.** Dump-Skript (Template-Editor oder `python_script`), das für die
vorhandenen Testlampen alle Geschwister-Entities ihrer Geräte ausgibt: `entity_id`,
`domain`, `translation_key`, `unique_id`, `original_name`, bei Selects zusätzlich
`options`. Ergebnis war die Grundlage für den inzwischen verworfenen `probe.py`
(Abschnitt 1); der Dump bleibt trotzdem nützlich, um zu verstehen, was ein Gerät
überhaupt anbietet. **Vor allem anderen.**

**Phase 1 — Nackter Wrapper.** `light.py` + `coordinator.py`. Relais an/aus, Zustands-
abbildung, Fähigkeiten durchreichen, Queue-Pfad mit fixem Timeout. Ohne Probe, ohne
Geste. Muss für sich funktionieren und getestet sein.

**Phase 2 — Probe. Verworfen (2026-09-06).** War: `probe.py` + Config Flow +
`diagnostics.py`, um `power_on_behavior` der Lampe auf `previous` zu setzen. Ersatzlos
entfernt, weil sie in fremde Hardware-Konfiguration schrieb (Begründung in Abschnitt 1);
an ihre Stelle tritt der Nachlauf. Die an echter Zigbee2MQTT-Hardware verifizierten
Messwerte bleiben in `docs/NOTES.md` stehen.

**Phase 3 — Geste.** `event.py`, `device_trigger.py`, `logbook.py`, Erkennungslogik im Koordinator,
`profiles.py`. Vorher an einer unkritischen Lampe testen, nicht an einer frisch
gepairten Tuya.

**Phase 4 — Discovery (optional).** Heuristik für Vorschläge im Config Flow: Lampen, die
exakt dann `unavailable` werden, wenn ein bestimmter Switch auf `off` geht, plus gleiche
Area, plus Namensähnlichkeit. Reicht für einen Vorschlag, den der Nutzer bestätigt.

**Status:** implementiert (`discovery.py`), aber im Config Flow per Default nicht
verdrahtet — im Praxistest an einer echten Instanz mit vielen Entities spürbar langsam
(Recorder-History-Scan über alle Licht/Switch-Paare) und mit zu wenigen brauchbaren
Treffern. Bleibt im Code, bis das entweder beschleunigt oder gezielter eingegrenzt wird.

---

## 8. Offene Punkte — nicht raten

Diese Werte gehören an echter Hardware verifiziert und dann kuratiert gepflegt:

- **Reset-Zyklenzahlen je Hersteller.** Größenordnungen sind bekannt (Tuya eher 3, IKEA
  eher 6), die exakten Werte hängen an der Firmware. `profiles.py` ist eine kuratierte
  Datei, die Nutzer per PR erweitern.
- **WizClick-Fensterlänge.** Liegt im Bereich weniger Sekunden, genauer Wert unbestätigt.
- **Grace-Period** für „Lampe dauerhaft weg". Aus passiver Beobachtung im Alltag
  ableiten, nicht aus erzeugten Zyklen.

Passive Kalibrierung ist erlaubt und erwünscht: Boot-Zeiten aus den ohnehin stattfindenden
Schaltvorgängen mitschreiben, Median und p95 bilden, p95 als Timeout verwenden. Aktive
Kalibrierung durch erzeugte Zyklen ist **verboten**.

---

## 9. Bewusst nicht enthalten

- Aktive Kalibrierung durch künstliche Power-Zyklen
- Soft-Off als Default
- WizClick als *Feature* (nur Schutz davor)
- `min_on`, Zyklusbudget, ausgefeilte Timing-Statistik
- Fest verdrahtete Adaptive-Lighting-Kopplung
- Eigener „Manual Override"-Zustands-Switch neben dem Gesten-Event (siehe Abschnitt 5,
  „Ausgänge") — im ersten Praxistest als unnötige zweite Entity erkannt
- **Schreiben in die Konfiguration fremder Hardware** (`power_on_behavior` der Lampe).
  Das Startverhalten gehört dem Nutzer, siehe Abschnitt 1
- Nachbau von `previous` in Software: kein Mitschreiben und Wiederherstellen des letzten
  Helligkeits-/Farbzustands. Der Nachlauf schaltet ohne Parameter ein und überlässt der
  Birne den Pegel — alles andere wäre dieselbe Bevormundung eine Ebene höher
