# Observatory Roof Controller — Logik-Dokumentation

Stand: 2026-10-06 · Abgeleitet aus `esphome-roro/core/logic_observatory.yaml`, den Antriebsmodulen `drive_*.yaml` und den Slot-Dateien `esphome-roro/core/slots/`

---

## 1. Systemarchitektur

Die Verdrahtung (welches Relais / welcher Eingang wofür) steht in `esphome-roro/config/roro-config.yaml` und ist
**zur Compile-Zeit festgelegt**. Für jede Funktion gibt es eine Slot-Datei in `esphome-roro/core/slots/`: Ist ein
Relais bzw. Eingang zugeordnet, hängt der Slot ein `logical_*`-Objekt an `phys_relay_N` / `phys_input_N`; ist er
`none`, entsteht ein **Platzhalter** ohne Entity in Home Assistant, der nichts tut bzw. nie etwas meldet. Die Logik
fragt deshalb nie, ob etwas verdrahtet ist, und referenziert **niemals** direkt `phys_relay_*` oder `phys_input_*`.
Was verdrahtet ist, kennt sie nur als Konstante (`roro_has_*` in `roro_config.h`, z. B. für "Limit-Schalter
vorhanden?").

Die Nummern in `roro-config.yaml` sind die Beschriftung der Platine, ab 1 (KC868-A8: Relais 1–8, D1–D8; KC868-A16:
Y01–Y16, X01–X16). Die Boards zählen intern ab 0: Ein Slot hängt sich an `phys_relay_(Nummer − 1)` bzw.
`phys_input_(Nummer − 1)`.

**Zwei Antriebe pro Hälfte:** Die Logik schaltet `logical_motor_open` usw.; das ist ein internes Paar
(`slots/motor_pair.yaml`), das den ersten Antrieb (`motor_relay_open`, Entity "Motor Open") und den zweiten
(`motor_relay_open_aux`, Entity "Motor Open Aux", aus `relay_open_aux_h1`) gemeinsam schaltet. Ohne zweiten Antrieb
ist dessen Schalter ein Platzhalter. Die Handschalter in HA sind die einzelnen Antriebe, jeweils mit eigener
Verriegelung gegen ihre Gegenrichtung.

**Handschalter und Leistungsrelais:** `slots/motor.yaml` legt pro Richtung und Antrieb zwei Schalter an: das interne
Relais `motor_relay_open` (das schaltet die Logik über das Paar, mit der Verriegelung) und den sichtbaren
Handschalter `motor_relay_open_manual` (Entity "Motor Open"), dessen Zustand das Relais ist. Der Handschalter
schaltet wie eine Sequenz zuerst das Leistungsrelais seiner Hälfte (`logical_power_hN`) ein, wartet
`cfg_power_relay_delay` und schaltet dann das Relais, sofern das Leistungsrelais dann noch an ist (Stop, E-STOP oder
die Ruhe-Prüfung haben es sonst abgeschaltet). Beim Ausschalten startet er `manual_power_off` (mode restart): nach
derselben Verzögerung geht das Leistungsrelais einer Hälfte aus, wenn kein Motorrelais der Hälfte mehr an ist und
keine Sequenz läuft; ein gemeinsames Leistungsrelais (`roro_power_shared`, `relay_power_h2 = relay_power_h1`)
wartet auf beide Hälften. Einschalten eines Handschalters und `stop_all_motors` stoppen das Skript.
Nach dem Start wartet der Handschalter (zwei `wait_until`), bis sein Endschalter frei ist und dann das Ende meldet,
und schaltet sich dann selbst aus (Relais aus, `manual_power_off`). Welcher Endschalter zählt, sagt
`roro_manual_limit` (`roro_limits.h`): bei einem Antrieb pro Hälfte die Endlage der Hälfte nach `limit_logic`, bei zwei
Antrieben der eigene Schalter (erster Antrieb: primärer, zweiter: Aux), wenn er verdrahtet ist. Nur der Wechsel zählt:
Ein Endschalter, der beim Start schon das Ende meldet (z. B. klemmend), hält den Handschalter nicht an. Geht das Relais
vorher aus (Ausschalten, Stop, E-STOP, Sequenz, Gegenrichtung), endet das Warten.

```mermaid
flowchart TB
    HA["Home Assistant\ncover_observatory_roof"]
    WB["Wandtaster-Slots\nwall_open / wall_close\n(on_press)"]
    ES["E-STOP-Slot\n(on_press, auch beim Booten)"]
    SOR["sequence_move (open)"]
    SCR["sequence_move (close)"]
    SAM["stop_all_motors"]
    EST["estop_triggered"]
    SMO["start_motors_open"]
    SMC["start_motors_close"]
    DRV["Antriebsmodul\ndrive_relay / drive_impulse\n(Hooks drive_*)"]
    LM["logical_motor_*\nlogical_power_h1/h2\nlogical_siren, aux_switch_N\n(Relais-Slots)"]
    PHY["phys_relay_0..N"]
    PHYIN["phys_input_0..N"]
    LIM["Eingangs-Slots (copy-Sensoren,\nNC-Inversion beim Kopieren)\nlogical_limit_*, unsafe_input_N,\nmount_parked, logical_estop"]
    WATCHDOG["unsafe_while_open\n(Watchdog 5s + beim Scharfwerden)\nunsafe_armed (Unsafe While Opening)"]

    HA -->|open_action| SOR
    HA -->|close_action| SCR
    HA -->|stop_action| SAM
    WB -->|sofort bei Änderung| SOR
    WB --> SCR
    ES --> EST --> SAM

    SOR --> SMO
    SCR --> SMC
    SMO --> DRV
    SMC --> DRV
    DRV --> LM
    LM --> PHY

    PHYIN -->|folgt jeder Änderung| LIM
    LIM -->|direkte Reads in Sequenzen,\nWatchdog und Cover| SOR
    LIM --> SCR

    WATCHDOG -->|unsafe + OPEN| SCR
```

### Roof state (Enum)

Der Zustand des Dachs ist **ein expliziter Wert**: das Global `roof_state` (Enum `RoofState` in `esphome-roro/core/roro_state.h`).
Den Text-Sensor "Observatory Status" setzt ausschließlich das Script `set_roof_state` aus diesem Wert
(`roro_state_text()`); Logik vergleicht `RS_*`-Konstanten und nie Texte.

| Enum | Status-Text | Bedeutung |
|---|---|---|
| `RS_UNKNOWN` | (leer) | noch nichts bekannt (nach dem Booten) |
| `RS_CLOSED` / `RS_OPEN` | `CLOSED` / `OPEN` | Dach steht am Endschalter, oder eine Sequenz endete erfolgreich |
| `RS_INTERMEDIATE` | `INTERMEDIATE` | an keinem Endschalter (angehalten, von Hand bewegt, ohne Endschalter unbekannt) |
| `RS_PRECHECK` `RS_WARNING` `RS_OPENING` `RS_CLOSING` | `Pre-Check...` `Warning...` `Opening...` `Closing...` | eine Sequenz läuft (`roro_state_is_sequence()`) |
| `RS_STOPPED` | `STOPPED` | Übergang nach Stopp/Fehler, wird zu INTERMEDIATE oder OPEN/CLOSED |

---

## 2. Sequence: Dach öffnen (`sequence_move`, `dir = 1`)

Öffnen und Schließen sind **ein** Skript (`sequence_move`, Parameter `dir`: 1 öffnen, -1 schließen, und `auto_close`). Aufgerufen wird es immer über `request_move`: dieselbe Richtung, die schon läuft, wird ignoriert, die andere Richtung ersetzt die laufende Sequenz (Modus `restart`). Nur STEP 1 und die Richtung der Motoren, Endschalter und Fahrzeiten unterscheiden sich.

Jeder Schritt läuft immer durch — "pass-through" wenn Feature nicht konfiguriert.

```mermaid
flowchart TD
    START(["Trigger: open_action\noder wall_open Button"])
    PRE["PRE: script.stop close-Sequenz + Impulse\nmotor_close/close_2 OFF\npower_h1/h2 OFF, siren OFF\nwar ein Zu-Relais an: 300 ms warten"]
    ESTOP{"estop_locked oder\nEndschalter-Konflikt?"}
    ABORT_E(["ABORT\nalarm = E-STOP ACTIVE\nbzw. Konflikt-Text (ohne CLEAR davor)"])
    OPEN_Q{"alarm = CLEAR\nstatus == OPEN?"}
    ABORT_O(["ABORT\nalready open"])
    U1{"Unsafe Before Opening\n== prevent?"}
    U2{"any unsafe_input\n1..4 armed?\n(nicht verdrahtet: nie)"}
    UO{"Unsafe Inputs\nOverride an?"}
    LOG_UO(["weiter\nLog: Öffnen trotz Unsafe-Eingang"])
    ABORT_U(["ABORT\nalarm = ERROR: Unsafe Condition!\nstatus = vorheriger Status"])
    SG{"H1: Endschalter verdrahtet\nODER travel_time > 0?"}
    ABORT_SG(["ABORT\nalarm = ERROR: No Limit + No Travel Time!\nstatus = vorheriger Status"])
    SG2{"roof_mode != single:\nH2: Endschalter verdrahtet\nODER travel_time > 0?"}
    ABORT_SG2(["ABORT\nalarm = ERROR: No Limit H2 + No Travel Time!\nstatus = vorheriger Status"])
    S3["STEP 3: Warnsirene\n(wenn cfg_enable_siren=ON)\ndelay warning_delay s\n→ 0s = sofortiger Pass-through\nCover meldet ab hier Opening"]
    S4["STEP 4\nroof_moving = true"]
    S5["STEP 5: start_motors_open\nstatus = Opening..."]
    S6["STEP 6: wait_until\nH1-limit UND H2-limit erreicht\n(single: nur H1)\noder Timeout"]
    S7["STEP 7: Stop\nmotor_open/open_2 OFF\npower_h1/h2 OFF"]
    E1{"Keine Limits\nkonfiguriert?"}
    E2{"Endschalter offen\n(roro_limit_open_h1/h2)\n== true?"}
    OK(["status = OPEN\nposition = 1.0"])
    ERR(["alarm = ERROR: Limit Not Reached!\nstatus = STOPPED"])

    START --> PRE --> ESTOP
    ESTOP -->|ja| ABORT_E
    ESTOP -->|nein| OPEN_Q
    OPEN_Q -->|ja| ABORT_O
    OPEN_Q -->|nein| U1
    U1 -->|nein| SG
    U1 -->|ja| U2
    U2 -->|nein| SG
    U2 -->|ja| UO
    UO -->|ja| LOG_UO
    LOG_UO --> SG
    UO -->|nein| ABORT_U
    SG -->|nein| ABORT_SG
    SG -->|ja| SG2
    SG2 -->|nein| ABORT_SG2
    SG2 -->|ja oder single| S3
    S3 --> S4 --> S5 --> S6 --> S7
    S7 --> E1
    E1 -->|ja: Timeout = Erfolg| OK
    E1 -->|nein| E2
    E2 -->|ja| OK
    E2 -->|nein| ERR
```

> **Cover ab STEP 3:** Haben die Prüfungen bestanden, veröffentlicht die Sequenz das Cover mit `current_operation`
> OPENING (beim Schließen CLOSING), also schon in der Warnzeit und nicht erst mit dem Motorstart. So sehen
> Home Assistant und der ASCOM-Alpaca-Dome sofort, dass der Befehl angenommen wurde. `stop_all_motors` setzt
> `IDLE`; bricht eine Sequenz in den Prüfungen ab, wird nichts veröffentlicht.
>
> **Status bei Abbruch:** Vor den Prüfungen (STEP 1 und 2) merkt sich die Sequenz den aktuellen Status
> (`state_before_check`) und setzt "Pre-Check...". Bricht sie in diesen Schritten ab, schreibt sie den vorherigen
> Status zurück. Der Grund steht nur im Alarm (`Alarm Status`). So bleibt der Status nie auf "Pre-Check..." hängen
> und der Auto-Close-Watchdog sieht weiter den echten Dachzustand.

### Timeout-Berechnung (Step 6 — OPEN)

| `roof_mode` | Timeout für Step 6 |
|---|---|
| `single` | `travel_time_open_h1` |
| `dual_sync` | `max(t_h1, t_h2)`, mind. 5 s |
| `dual_stagger` | `max(t_h1 − stagger_delay, t_h2)`, mind. 5 s |

> Der `stagger_delay` ist bereits in `start_motors` (Step 5) abgelaufen. Step 6 misst nur die verbleibende Zeit.

---

## 3. Sequence: Dach schließen (`sequence_move`, `dir = -1`)

Identisch zur Open-Sequenz mit zwei Unterschieden in STEP 1 und STEP 3.

```mermaid
flowchart TD
    START(["Trigger: close_action\noder wall_close Button"])
    PRE["PRE: script.stop open-Sequenz + Impulse\nmotor_open/open_2 OFF\npower_h1/h2 OFF, siren OFF\nwar ein Auf-Relais an: 300 ms warten"]
    ESTOP{"estop_locked oder\nEndschalter-Konflikt?"}
    ABORT_E(["ABORT\nalarm = E-STOP ACTIVE\nbzw. Konflikt-Text (ohne CLEAR davor)"])
    CLOSED_Q{"alarm = CLEAR\n(automatisch: Auto-Close: Unsafe!)\nstatus == CLOSED?"}
    ABORT_C(["ABORT\nalready closed"])
    MP{"cfg_require_parked\n== ON?"}
    MP2{"mount_parked\n== true?"}
    MP3{"Auto-Close (Watchdog) UND\ncfg_require_parked_auto_close\n== OFF?"}
    BYPASS(["weiter\nalarm = Auto-Close: Unsafe!\n(mount NOT parked)"])
    ABORT_MP(["ABORT\nalarm = ERROR: Mount Not Parked!\nstatus = vorheriger Status"])
    SG["STEP 2: Safety Guard\n(identisch zu OPEN\nbut für close limits/travel_time)"]
    S3["STEP 3: Warnsirene\n(identisch zu OPEN)"]
    S4["STEP 4\nroof_moving = true"]
    S5["STEP 5: start_motors_close\nstatus = Closing..."]
    S6["STEP 6: wait_until\nH1-limit UND H2-limit erreicht\noder Timeout"]
    S7["STEP 7: Stop\nmotor_close/close_2 OFF\npower_h1/h2 OFF"]
    E1{"Keine Limits\nkonfiguriert?"}
    E2{"Endschalter zu\n(roro_limit_close_h1/h2)\n== true?"}
    OK(["status = CLOSED\nposition = 0.0"])
    ERR(["alarm = ERROR: Limit Not Reached!\nstatus = STOPPED\nAuto-Close: drive_fault = true"])

    START --> PRE --> ESTOP
    ESTOP -->|ja| ABORT_E
    ESTOP -->|nein| CLOSED_Q
    CLOSED_Q -->|ja| ABORT_C
    CLOSED_Q -->|nein| MP
    MP -->|nein| SG
    MP -->|ja| MP2
    MP2 -->|ja| SG
    MP2 -->|nein| MP3
    MP3 -->|ja| BYPASS
    MP3 -->|nein| ABORT_MP
    BYPASS --> SG
    SG --> S3 --> S4 --> S5 --> S6 --> S7
    S7 --> E1
    E1 -->|ja: Timeout = Erfolg| OK
    E1 -->|nein| E2
    E2 -->|ja| OK
    E2 -->|nein| ERR
```

---

## 4. Sub-Sequenz: `start_motors_open` / `start_motors_close`

Der Antrieb ist ein **Modul**, das `roro-config.yaml` (`drive: relay | impulse`) per Dateiname einbindet:
`esphome-roro/core/drive_relay.yaml` oder `drive_impulse.yaml`. Beide definieren `start_motors_open/close` (nur
der jeweilige Zweig des Diagramms unten) und sechs **Hooks**, die Sequenzen und `stop_all_motors` aufrufen, ohne
den Antrieb zu kennen:

| Hook | Relais-Antrieb | Impuls-Antrieb |
|---|---|---|
| `drive_abort_open` / `drive_abort_close` | bricht `start_motors_*` ab (z. B. in der Stagger-Wartezeit) | zusätzlich die laufenden Impuls-Scripts dieser Richtung |
| `drive_prepare(new_dir)` | nichts | Stopp-Impuls, wenn der Antrieb in die Gegenrichtung läuft (siehe Abschnitt 12) |
| `drive_stop` | nichts | Stopp-Impuls für laufende Hälften (Stop, E-STOP) |
| `drive_finish` | nichts | vergisst die gemerkten Fahrtrichtungen (Ende einer Sequenz) |
| `drive_not_moving(half)` | nichts | vergisst die Fahrtrichtung der Hälfte, deren Endschalter nicht freigegeben hat (kein Stopp-Impuls, er würde den Antrieb starten) |

Beide Module starten außerdem `release_check_h1` / `h2` (Abschnitt 8), sobald der Antrieb einer Hälfte anläuft.

`stop_all_motors` und die PRE-STEPs der Sequenzen rufen `drive_abort_*` auf: Ein Stopp während der
Stagger-Wartezeit bricht damit auch den Start der zweiten Hälfte ab (vorher lief `start_motors_*` nach dem Stopp
weiter und schaltete die zweite Hälfte an).

```mermaid
flowchart TD
    START(["start_motors_open"])
    CM{"drive (Modul)?"}
    DR_H1["logical_power_h1 ON\ndelay: power_on_delay × 1000 ms\nlogical_motor_open ON"]
    IMP_H1["impulse_open_h1 ausführen\nwarte bis abgeschlossen"]
    STAG{"roof_mode ==\ndual_stagger?"}
    DELAY["delay: stagger_delay × 1000 ms"]
    H2CHECK{"roof_mode ==\nsingle?"}
    DONE1(["fertig\n(H2 übersprungen)"])
    CM2{"drive (Modul)?"}
    DR_H2["logical_power_h2 ON\ndelay: power_on_delay × 1000 ms\nlogical_motor_open_2 ON"]
    IMP_H2["impulse_open_h2 ausführen\nwarte bis abgeschlossen"]
    DONE2(["fertig"])

    START --> CM
    CM -->|relay| DR_H1
    CM -->|impulse| IMP_H1
    DR_H1 --> STAG
    IMP_H1 --> STAG
    STAG -->|ja| DELAY --> H2CHECK
    STAG -->|nein| H2CHECK
    H2CHECK -->|ja| DONE1
    H2CHECK -->|nein: dual_sync / dual_stagger| CM2
    CM2 -->|relay| DR_H2
    CM2 -->|impulse| IMP_H2
    DR_H2 --> DONE2
    IMP_H2 --> DONE2
```

> `start_motors_close` ist identisch, aber mit `logical_motor_close` / `impulse_close_h1/h2`.
> Auf das Power-Relais wird nur bei einer Hälfte gewartet, bei der `relay_power_hN` verdrahtet ist (`roro_has_power_hN`).

---

## 5. Antrieb `relay` (H-Brücke)

Motor bleibt EIN bis Schritt 7 der Hauptsequenz ihn abschaltet.
`power_relay` = optionales Schütz/Spannungsversorgung vor den Richtungsrelais.

```mermaid
sequenceDiagram
    participant Seq as sequence_move
    participant PH1 as logical_power_h1
    participant MO as logical_motor_open
    participant R as phys_relay_X

    Note over Seq: STEP 5: start_motors_open
    Seq->>PH1: turn_on
    PH1->>R: turn_on (power relay)
    Note over Seq: delay power_on_delay × 1000 ms
    Seq->>MO: turn_on
    MO->>R: turn_on (open relay)
    Note over Seq: STEP 6: wait_until limit ODER timeout
    Note over Seq: STEP 7: stop
    Seq->>MO: turn_off
    MO->>R: turn_off
    Seq->>PH1: turn_off
    PH1->>R: turn_off
```

---

## 6. Antrieb `impulse` (Pulse-Paar und Toggle)

Motor erhält nur einen kurzen Impuls. Der Motor läuft danach per eigenem Mechanismus
(Garagentor-Steuerung) und stoppt selbst am Endanschlag.

```mermaid
sequenceDiagram
    participant Seq as start_motors_open
    participant IMP as impulse_open_h1
    participant PH1 as logical_power_h1
    participant MO as logical_motor_open
    participant R as phys_relay_X

    Seq->>IMP: script.execute
    IMP->>PH1: turn_on
    PH1->>R: turn_on (power relay)
    Note over IMP: delay power_on_delay × 1000 ms
    IMP->>MO: turn_on
    MO->>R: turn_on (direction relay)
    Note over IMP: delay impulse_duration_h1 ms (100–2000 ms)
    IMP->>MO: turn_off
    MO->>R: turn_off
    IMP->>PH1: turn_off
    PH1->>R: turn_off
    Note over Seq: wait_until impulse_open_h1 fertig
    Note over Seq: Danach: STEP 6 wartet auf Limit-Schalter
```

**Pulse-Paar vs. Toggle:**

| Verdrahtung | `logical_motor_open` | `logical_motor_close` |
|---|---|---|
| Toggle: `relay_open_hN == relay_close_hN` | → gleiches `phys_relay_X` (Toggle-Taste) | → gleiches `phys_relay_X` (Toggle-Taste) |
| Paar: `relay_open_hN != relay_close_hN` | → eigenes `phys_relay_X` (Open-Taste) | → eigenes `phys_relay_Y` (Close-Taste) |

Die Logik selbst unterscheidet nicht zwischen beiden: es ist reine Verdrahtung in `roro-config.yaml`. Ein Toggle ist nur mit `drive: impulse` erlaubt (sonst bricht `checks.yaml` ab).

---

## 7. Dach-Modus: `single` vs. `dual_sync` vs. `dual_stagger`

```mermaid
flowchart LR
    subgraph single ["roof_mode = single"]
        s1["H1 Motor starten"]
        s2["Warte auf H1-Limit\nTimeout: t_h1"]
        s1 --> s2
    end

    subgraph dual_sync ["roof_mode = dual_sync"]
        d1["H1 Motor starten"]
        d2["H2 Motor starten\n(sofort)"]
        d3["Warte auf H1 UND H2 Limit\nTimeout: max(t_h1, t_h2), mind. 5s"]
        d1 --> d2 --> d3
    end

    subgraph dual_stagger ["roof_mode = dual_stagger"]
        t1["H1 Motor starten"]
        t2["delay: stagger_delay s"]
        t3["H2 Motor starten"]
        t4["Warte auf H1 UND H2 Limit\nTimeout: max(t_h1 − stagger, t_h2), mind. 5s"]
        t1 --> t2 --> t3 --> t4
    end
```

---

## 8. Limit-Auswertung (`roro_limit_open_h1` usw.)

Kein Polling und keine zwischengespeicherten Werte: Die Limit-Sensoren (`logical_limit_*`) sind `copy`-Sensoren der
Eingänge und folgen jeder Änderung sofort (bei `nc_inputs` invertiert). Wer den Zustand braucht (Sequenzen STEP 6
und 8, Cover-Lambda, Stopp-Impuls), rechnet ihn mit den Funktionen aus `roro_limits.h` direkt aus den Sensor-Werten
aus, also immer mit dem aktuellen Stand.

```mermaid
flowchart LR
    P["logical_limit_open\n(primary)"]
    A["logical_limit_open_aux\n(aux)"]
    LOGIC{"limit_logic_open"}
    OUT1["Endschalter offen\n= primary"]
    OUT2["Endschalter offen\n= aux"]
    OUT3["Endschalter offen\n= primary OR aux"]
    OUT4["Endschalter offen\n= primary AND aux"]

    P --> LOGIC
    A --> LOGIC
    LOGIC -->|primary| OUT1
    LOGIC -->|aux| OUT2
    LOGIC -->|or| OUT3
    LOGIC -->|and| OUT4
```

> Gleiches Prinzip für `roro_limit_close_h1` und alle H2-Varianten, alle über `roro_limit()`
> (`esphome-roro/core/roro_limits.h`).
>
> **Nicht verdrahtete Schalter zählen nicht mit:** Ist der Aux-Schalter `none`, entscheidet allein der primäre
> Schalter (egal welche Logik); ist der primäre `none` und nur der Aux verdrahtet, entscheidet der Aux. Erst wenn
> beide verdrahtet sind, gilt die Logik `primary`/`aux`/`or`/`and`. Ein nicht verdrahteter Schalter ist ein
> Platzhalter, der nie "am Limit" meldet.

### Endschalter-Überwachung

Drei Prüfungen ergänzen den Fahrzeit-Timeout (STEP 6/8):

- **Freigabe (`release_check_h1` / `h2`):** Das Antriebsmodul startet das Script, sobald der Antrieb einer Hälfte
  anläuft (Relais an bzw. Startimpuls). Es merkt sich, welche Schalter der Startposition an sind (Öffnen: die
  Zu-Schalter; Bit 1 primär, Bit 2 aux in `release_mask_h*`), und wartet `cfg_limit_release_time` darauf, dass sie
  freigeben. Bleibt einer an: `drive_fault = true`, Hook `drive_not_moving(half)` (Impulsantrieb: kein Stopp-Impuls
  für die Hälfte, die nicht angelaufen ist), `stop_all_motors`, Alarm `ERROR: <Schalter> Not Released!`. Der
  Watchdog startet keine automatische Fahrt, solange `drive_fault` gesetzt ist; `request_move` ohne `auto_close`
  (Cover, Wandtaster) löscht es. Gestoppt wird das Script von `stop_all_motors`, im PRE-STEP und in STEP 7. Eine
  automatische Schließfahrt, die mit `Limit Not Reached` endet, setzt `drive_fault` ebenfalls (STEP 8).
- **Auf und Zu gleichzeitig (`limits_changed`):** Jeder verdrahtete Endschalter ruft bei jeder Änderung (und mit
  seinem ersten Zustand nach dem Boot) `limits_changed` auf. Sind ein Auf- und ein Zu-Schalter derselben Hälfte an,
  steht die Hälfte in `limit_conflict` (0 = keine). Eine laufende Sequenz stoppt, der PRE-STEP verweigert jede
  Fahrt, das Cover-Lambda meldet `INTERMEDIATE` (Position unbekannt).
- **Änderung im Ruhezustand (`limits_changed`, nur `drive: relay`):** Ändert sich ein Schalter, obwohl keine
  Sequenz läuft und kein Motor-Schalter an ist, gehen Motoren und Leistungsrelais aus, Alarm
  `ERROR: <Schalter> Changed While Idle!`. Nicht in den ersten 5 s nach dem Boot (`boot_ms`), nicht in den 3 s nach
  einer Bewegung (`last_motion_ms`, ein 250-ms-Intervall) und nicht bei der Änderung, die einen Konflikt beendet.
  Die Drift-Warnung des Cover-Lambdas überschreibt keinen `ERROR`-Alarm.

---

## 9. Unsafe Input: Arm/Cooldown

Jeder verdrahtete Unsafe-Eingang (`input_unsafe_N`) ist ein `copy`-Sensor mit zwei Filtern; der Sensor
`Unsafe Input N` zeigt den **scharfen** Zustand. `raw` = Eingang nach NC-Inversion.

* `delayed_on` = `Unsafe N Arm Delay`: `raw` muss so lange **ununterbrochen** aktiv sein, bevor der Sensor `true` wird.
  Fällt `raw` vorher weg, beginnt die Zeit von vorn.
* `delayed_off` = `Unsafe N Cooldown`: nach dem Wegfall von `raw` bleibt der Sensor so lange `true`; kehrt `raw` zurück,
  beginnt die Zeit von vorn.

```mermaid
stateDiagram-v2
    [*] --> UNARMED

    UNARMED --> UNARMED : raw = false
    UNARMED --> ARMING : raw = true\nTimer arm_delay startet

    ARMING --> UNARMED : raw = false\nTimer verworfen
    ARMING --> ARMED : arm_delay abgelaufen\nsensor = true

    ARMED --> ARMED : raw = true
    ARMED --> COOLING : raw = false\nTimer cooldown startet

    COOLING --> ARMED : raw = true\nTimer verworfen
    COOLING --> UNARMED : cooldown abgelaufen\nsensor = false
```

> Die Delays sind Betriebswerte und werden bei jedem Signalwechsel neu gelesen. Nach dem Booten meldet der Sensor sofort
> `false` ("nicht scharf") statt "unbekannt"; ein Signal, das schon beim Booten aktiv ist, wird nach der Arm-Zeit scharf.
> Ein nicht verdrahteter Eingang ist ein Platzhalter, der nie scharf wird.

**Override** (`core/slots/unsafe_override.yaml`, nur mit mindestens einem verdrahteten Unsafe-Eingang): Solange der Schalter
`Unsafe Inputs Override` an ist, übergehen STEP 1 (Öffnen), `unsafe_armed` und der Watchdog die scharfen Eingänge; die Sensoren zeigen weiter
den echten Zustand, E-STOP, Endschalter-Prüfungen und Mount Parked gelten weiter. Beim Einschalten wird das Ende gesetzt
(`millis()` + `Unsafe Override Duration` in Minuten); ein Intervall von 1 s schaltet ihn danach aus und zählt
`Unsafe Override Remaining` herunter (veröffentlicht nur bei einer Änderung). Eine geänderte Dauer gilt ab dem nächsten
Einschalten. Nach einem Neustart ist er aus (`ALWAYS_OFF`). `Alarm Status` bleibt unberührt, weil Safety-Regeln auf
„nicht `CLEAR`" sonst für die ganze Zeit unsafe melden würden. In der Simulation ist eine Minute eine Sekunde
(Build-Flag `RORO_MINUTE_MS`).

---

## 10. Unsafe: während des Öffnens und bei stehendem Dach

Drei Auswahlfelder (`core/slots/cfg_unsafe.yaml`, nur mit mindestens einem verdrahteten Unsafe-Eingang, sonst interne
Platzhalter mit dem Standard) sagen, was ein scharfer Eingang tut:

| Feld | Optionen (Standard zuerst) | Wo |
|---|---|---|
| `Unsafe Before Opening` | `allow`, `prevent` | STEP 1 der Öffnen-Sequenz (Abschnitt 2) |
| `Unsafe While Opening` | `continue`, `stop`, `close` | `unsafe_armed`, beim Scharfwerden während einer Öffnen-Sequenz |
| `Unsafe While Open` | `nothing`, `close`, `close_if_fully_open` | `unsafe_while_open`, alle 5 s und beim Scharfwerden |

Jeder Unsafe-Eingang ruft beim Scharfwerden (`on_press` nach der Arm-Zeit, `slots/unsafe.yaml`) `unsafe_armed` auf. Nur
das Scharfwerden zählt: Ein Eingang, der schon beim Start des Öffnens scharf war, dreht das Dach nicht um
(`Unsafe Before Opening: allow` hat das Öffnen erlaubt).

```mermaid
flowchart TD
    ARM(["unsafe_input_N wird scharf"])
    OV{"Unsafe Inputs\nOverride an?"}
    SEQ{"sequence_move läuft\nUND seq_dir > 0?"}
    ACT{"Unsafe While Opening?"}
    MOV{"roof_moving?\n(Motoren laufen)"}
    CONT(["weiter bis OPEN\n(danach Unsafe While Open)"])
    STOP(["stop_all_motors\nalarm = ERROR: Unsafe Condition!"])
    REV(["request_move(close, auto_close)\nPRE-STEP kehrt um (300 ms)\nalarm = Auto-Close: Unsafe!"])
    CANCEL(["unsafe_cancel_opening:\nSequenz + Sirene stoppen,\nStatus = vor dem Pre-Check,\nalarm = ERROR: Unsafe Condition!"])
    WASC{"close UND Dach war\nnicht CLOSED?"}
    WO(["unsafe_while_open\nsofort prüfen"])
    NOP(["nichts"])

    ARM --> OV
    OV -->|ja| NOP
    OV -->|nein| SEQ
    SEQ -->|nein| WO
    SEQ -->|ja| ACT
    ACT -->|continue| CONT
    ACT -->|stop / close| MOV
    MOV -->|ja, stop| STOP
    MOV -->|ja, close| REV
    MOV -->|nein: Pre-Check / Warnzeit| CANCEL
    CANCEL --> WASC
    WASC -->|ja| REV
    WASC -->|nein| NOP
```

`unsafe_while_open` (Watchdog alle 5 s, und sofort aus `unsafe_armed`):

```mermaid
flowchart TD
    TICK(["alle 5 Sekunden\noder Scharfwerden"])
    A1{"Unsafe While Open\n== nothing?"}
    A1B{"Unsafe Inputs Override an,\ndrive_fault (Endschalter nicht freigegeben,\nAuto-Close nicht angekommen),\nestop_locked oder limit_conflict?"}
    A2{"roof_moving, sequence_move läuft\nODER status = Pre-Check... / Warning...\n/ Opening... / Closing...?"}
    A2M{"ein Motor-Relais an?\n(Handschalter Motor Open/Close)"}
    A3{"status?"}
    A4{"Unsafe While Open\n== close?"}
    UCHK{"any unsafe_input_1..4\n== armed?"}
    SKIP(["überspringen"])
    AUTOCLOSE(["request_move(close, auto_close) ausführen\n(die Sequenz setzt alarm = Auto-Close: Unsafe!,\nein Fehler der Prüfungen ersetzt ihn)"])

    TICK --> A1
    A1 -->|ja| SKIP
    A1 -->|nein| A1B
    A1B -->|ja| SKIP
    A1B -->|nein| A2
    A2 -->|ja| SKIP
    A2 -->|nein| A2M
    A2M -->|ja| SKIP
    A2M -->|nein| A3
    A3 -->|OPEN| UCHK
    A3 -->|CLOSED| SKIP
    A3 -->|sonst: leer / INTERMEDIATE / STOPPED / ERROR| A4
    A4 -->|nein: close_if_fully_open| SKIP
    A4 -->|ja| UCHK
    UCHK -->|nein| SKIP
    UCHK -->|ja| AUTOCLOSE
```

> Die Handschalter `Motor Open/Close` übergehen die Unsafe-Eingänge (README, „Manual override“): Solange ein Motor-Relais
> außerhalb einer Sequenz an ist, handelt `unsafe_while_open` nicht; nach dem Ausschalten prüft der nächste 5-s-Takt.

---

## 11. E-STOP Flow und Wandtaster

E-STOP und Wandtaster sind `copy`-Sensoren ihrer Eingänge (bei `nc_inputs` invertiert, "aktiv" heißt also immer
"betätigt"). Sie reagieren sofort auf den Wechsel in den aktiven Zustand (`on_press`), nicht erst nach einem
Polling-Takt.

```mermaid
flowchart TD
    ESIN(["logical_estop\nwird aktiv\n(auch beim Booten)"])
    WBIN(["Wandtaster wird aktiv\n(nur im Betrieb, nicht beim Booten)"])
    WBO(["request_move(open)\nauslösen"])
    WBC(["request_move(close)\nauslösen"])
    ESTOP_ACT["estop_triggered:\nestop_locked = true\nstop_all_motors\nalarm = E-STOP ACTIVE\nstatus = STOPPED"]
    LOCKED["Alle weiteren Open/Close-Anfragen\nblockiert (PRE-STEP-Check)"]
    RESET{"Reset E-STOP\nButton gedrückt?"}
    FREE{"E-STOP-Eingang\nnoch aktiv?\n(logical_estop.state)"}
    REFUSED(["Reset abgelehnt\nalarm = E-STOP ACTIVE:\nrelease the E-STOP first"])
    CLEARED(["estop_locked = false\nstatus = STOPPED\nNeuer Open/Close möglich"])

    ESIN --> ESTOP_ACT
    ESTOP_ACT --> LOCKED
    LOCKED --> RESET
    RESET --> FREE
    FREE -->|ja| REFUSED
    FREE -->|nein| CLEARED
    WBIN -->|wall_open| WBO
    WBIN -->|wall_close| WBC
```

> **NC-Verdrahtung:** Steht der Eingang in `nc_inputs`, gilt er als betätigt, wenn die Schleife **öffnet**
> (Taster gedrückt, Drahtbruch oder beim Booten bereits offene Schleife). Die Entprellung (`delayed_on`) wirkt nur beim
> Einschalten des rohen Eingangs, das Öffnen einer NC-Schleife wird also sofort erkannt. Nach dem Stopp folgt der
> Status wieder den Endschaltern (Abschnitt 13), der Grund bleibt im Alarm (`E-STOP ACTIVE`), bis eine Sequenz ihn löscht.
>
> **Erster Zustand nach dem Booten:** Die Eingänge (`phys_input_N`) melden ihren ersten Zustand wie jede spätere Änderung
> (`trigger_on_initial_state`), sonst würde ein Dach, das beim Booten auf dem Endschalter steht, nicht erkannt. Beim
> E-STOP ist das gewollt: ein beim Booten betätigter E-STOP sperrt die Steuerung sofort. Ein beim Booten gehaltener
> Wandtaster löst dagegen nichts aus.
>
> **Erster Wert des Alarms:** `Alarm Status` hat nach dem Booten keinen Wert, bis etwas ihn setzt. `boot.yaml` setzt
> ihn `debounce_limit_ms` + 1 s nach dem Boot (die Eingänge haben dann ihren ersten Zustand gemeldet), aber nur, wenn
> er noch leer ist: `E-STOP ACTIVE` bei `estop_locked`, der Konflikt-Text bei `limit_conflict`, sonst `CLEAR`. Ein
> E-STOP oder Konflikt beim Booten hat den Alarm vorher schon selbst gesetzt; ein `CLEAR` davor gibt es nicht.
>
> **Nicht verdrahteter E-STOP:** ein Platzhalter, der nie aktiv wird (der Reset-Button bleibt vorhanden).

---

## 12. `stop_all_motors`

Aufgerufen von: Cover-Stop-Action, E-STOP Handler, PRE-STEP der Sequenzen (Gegenseite abbrechen).

```mermaid
flowchart TD
    START(["stop_all_motors"])
    SCRIPTS["script.stop:\nsequence_move\nsequence_warning_siren\nrelease_check_h1 / h2\nmanual_power_off\nHooks drive_abort_open / drive_abort_close\n(start_motors_*, bei Impuls auch impulse_*)"]
    RELAYS["switch.turn_off:\nmotor_open, motor_open_2\nmotor_close, motor_close_2\npower_h1, power_h2\nsiren"]
    FLAGS["roof_moving = false"]
    STATUS{"Aktueller Status?"}
    KEEP(["Status unverändert\n(OPEN / CLOSED / E-STOP ACTIVE)"])
    SET_STOP(["status = STOPPED"])
    COVER["cover: current_operation = IDLE\npublish_state"]
    IMP["Hook drive_stop\n(Relais-Antrieb: nichts, Impuls-Antrieb:\nimpulse_stop_h1 / h2 mit new_dir = 0)"]

    START --> SCRIPTS --> RELAYS --> FLAGS --> STATUS
    STATUS -->|OPEN, CLOSED, E-STOP ACTIVE| KEEP
    STATUS -->|sonst| SET_STOP
    KEEP --> COVER
    SET_STOP --> COVER
    COVER --> IMP
```

### Stopp-Impuls bei Impulsantrieben (`impulse_stop_h1` / `h2`)

Gilt nur für `drive: impulse` (`drive_impulse.yaml`, Hooks `drive_prepare` und `drive_stop`). Ein Impulsantrieb fährt nach dem Startimpuls von selbst weiter, Relais ausschalten stoppt ihn also nicht. Jeder
Startimpuls merkt sich die Fahrtrichtung der Hälfte (`impulse_dir_h1/h2`: 1 öffnet, -1 schließt). Der Stopp ist
ein weiterer Impuls auf das Relais der laufenden Richtung (Toggle-Antrieb: dasselbe Relais), mit Power-Relais und
Verzögerung wie beim Start, danach 500 ms Ruhe.

| Aufruf | `new_dir` | Wirkung |
|---|---|---|
| `stop_all_motors` (Stop, E-STOP) | 0 | Impuls, wenn die Hälfte läuft |
| PRE-STEP von `sequence_move` beim Öffnen (`dir = 1`) | 1 | Impuls nur, wenn die Hälfte **schließt** |
| PRE-STEP von `sequence_move` beim Schließen (`dir = -1`) | -1 | Impuls nur, wenn die Hälfte **öffnet** |

Es wird **kein** Impuls gesendet, wenn die Hälfte schon am Endschalter steht (der Antrieb hält selbst an, ein Impuls
würde einen Toggle-Antrieb wieder starten), wenn die Hälfte nicht gestartet wurde (z. B. Stagger-Wartezeit) oder
nach einem Fahrzeit-Timeout ("Limit Not Reached", Antriebszustand unbekannt). Eine Sequenz löscht die gemerkten
Richtungen in STEP 7. Das PRE-STEP stoppt einen Antrieb, der noch in die Gegenrichtung läuft, vor der Warnzeit:
so kehrt auch ein Toggle-Antrieb um (Stopp-Impuls, dann Startimpuls), und ein Paar-Antrieb läuft nicht während der
Warnzeit weiter.

---

## 13. Cover Position Lambda (kontinuierliche Auswertung)

Bestimmt die in Home Assistant angezeigte Position.
Läuft **nur** wenn keine aktive Bewegung stattfindet.

```mermaid
flowchart TD
    START(["Cover Lambda\nkontinuierlich"])
    MOVING{"status == Opening..\nClosing..\nWarning..\nPre-Check..?"}
    SKIP(["return {} — keine Änderung\nSequenz-publish_state ist Source of Truth"])
    LIM_C{"Endschalter zu H1\n(dual: UND H2) == true?"}
    POS0(["position = CLOSED = 0.0\nstatus = CLOSED (falls anders)"])
    LIM_O{"Endschalter offen H1\n(dual: UND H2) == true?"}
    POS1(["position = OPEN = 1.0\nstatus = OPEN (falls anders)"])
    NOLIM_C{"Keine Close-Limits\nverdrahtet UND\nstatus == CLOSED?"}
    NOLIM_O{"Keine Open-Limits\nverdrahtet UND\nstatus == OPEN?"}
    DRIFT{"Drift-Erkennung:\nStatus war OPEN/CLOSED\naber kein Limit aktiv\n(Warnung nicht, solange ein Motorrelais der Gegenrichtung\nan ist oder in den 3 s danach: last_open_ms / last_close_ms;\nein Endschalter, der direkt nach der Ankunft abfällt, warnt)"}
    WARN1(["alarm = WARNING: Roof drifted from OPEN limit!\nstatus = INTERMEDIATE\nposition = 0.5"])
    WARN2(["alarm = WARNING: Roof drifted from CLOSE limit!\nstatus = INTERMEDIATE\nposition = 0.5"])
    INT(["status = INTERMEDIATE\nposition = 0.5"])

    START --> MOVING
    MOVING -->|ja| SKIP
    MOVING -->|nein| LIM_C
    LIM_C -->|ja| POS0
    LIM_C -->|nein| LIM_O
    LIM_O -->|ja| POS1
    LIM_O -->|nein| NOLIM_C
    NOLIM_C -->|ja| POS0
    NOLIM_C -->|nein| NOLIM_O
    NOLIM_O -->|ja| POS1
    NOLIM_O -->|nein| DRIFT
    DRIFT -->|status war OPEN| WARN1
    DRIFT -->|status war CLOSED| WARN2
    DRIFT -->|STOPPED oder leer| INT
```

> **Der Status folgt den Endschaltern.** Ist ein Endschalter aktiv (in den Zwei-Hälften-Modi beide Hälften), setzt
> das Lambda den Status auf "OPEN" bzw. "CLOSED", auch nach einem Neustart (Status vorher leer), nach einem Stopp
> oder E-STOP am Endschalter, nach einem abgebrochenen Ablauf oder wenn das Dach von Hand bewegt wurde. Die
> Override-Buttons ("Mark Roof as OPEN/CLOSED") gibt es deshalb nur ohne Endschalter für ihre Richtung
> (`slots/override_button.yaml`, eingebunden in `roro.yaml`). Ohne Endschalter lässt sich der
> Zustand nach einem Neustart nicht ermitteln (Status "INTERMEDIATE"), dann entscheidet `Unsafe While Open`
> (`close` schließt, `close_if_fully_open` nicht).
>
> **Keine Beruhigungszeit mehr:** Die Endschalter folgen den Eingängen sofort, nach einem Stopp ist der Stand also nicht
> veraltet. Beim Booten kann der Status kurz auf `INTERMEDIATE` stehen, bis die Eingänge ihren ersten Zustand gemeldet
> haben, und folgt dann den Endschaltern. Ein Drift-Hinweis ersetzt nie den Alarm `E-STOP ACTIVE`.
>
> **"STOPPED" ist nur ein Übergangsstatus:** Steht das Dach nach einem Stopp nicht auf einem Endschalter, macht das
> Lambda sofort "INTERMEDIATE" daraus; steht es auf einem, den passenden Endstatus.

---

## Konfigurationsmatrix: Unterstützte Kombinationen

`roof_mode` und `drive` stehen in `roro-config.yaml`; das Relais-Paar (Toggle oder Paar) ergibt sich aus der Verdrahtung.

| `roof_mode` | `drive` | H1 Relais | H2 Relais | Impulse | Power Relay |
|---|---|---|---|---|---|
| single | relay | open + close | — | — | optional |
| single | impulse | Toggle (open = close) oder open + close | — | ja | optional |
| dual_sync | relay | open + close | open_2 + close_2 | — | optional (je Hälfte oder gemeinsam) |
| dual_sync | impulse | Toggle oder open + close | Toggle oder open_2 + close_2 | ja | optional (je Hälfte oder gemeinsam) |
| dual_stagger | relay | open + close | open_2 + close_2 | — | optional (je Hälfte oder gemeinsam) |
| dual_stagger | impulse | Toggle oder open + close | Toggle oder open_2 + close_2 | ja | optional (je Hälfte oder gemeinsam) |
