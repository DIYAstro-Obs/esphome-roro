# Observatory Roof Controller — Logik-Dokumentation

Stand: 2026-10-05 · Abgeleitet aus `esphome-roro/core/logic_observatory.yaml` und `esphome-roro/core/io_routing.yaml`

---

## 1. Systemarchitektur

Alle Schichten kommunizieren ausschließlich über das virtuelle Interface (`logical_*`).
`logic_observatory.yaml` referenziert **niemals** direkt `phys_relay_*` oder `phys_input_*`.

```mermaid
flowchart TB
    HA["Home Assistant / MQTT\ncover_observatory_roof"]
    WB["phys_input_0..7\n(on_state)"]
    HIP["handle_input_change\n(NC-bereinigt)\nio_routing.yaml"]
    SOR["sequence_open_roof"]
    SCR["sequence_close_roof"]
    SAM["stop_all_motors"]
    SMO["start_motors_open"]
    SMC["start_motors_close"]
    IMP["impulse_open/close_h1/h2"]
    LMO["logical_motor_open/open_2\nlogical_power_h1/h2"]
    LMC["logical_motor_close/close_2\nlogical_power_h1/h2"]
    PHY["phys_relay_0..7"]
    INTERVAL["250ms Interval\nio_routing.yaml"]
    PHYIN["phys_input_0..7\n(XOR NC-Inversion)"]
    VLS["logical_limit_open/close\nlogical_limit_*_aux\nunsafe_input_1..4\nmount_parked"]
    WATCHDOG["Auto-Close Watchdog\n5s Interval\nlogic_observatory.yaml"]

    HA -->|open_action| SOR
    HA -->|close_action| SCR
    HA -->|stop_action| SAM
    WB --> HIP
    HIP -->|cfg_wall_open| SOR
    HIP -->|cfg_wall_close| SCR
    HIP -->|cfg_estop| SAM

    SOR --> SMO
    SCR --> SMC
    SMO -->|dual_relay| LMO
    SMO -->|impulse| IMP
    SMC -->|dual_relay| LMC
    SMC -->|impulse| IMP
    IMP --> LMO
    IMP --> LMC
    LMO -->|io_routing routes| PHY
    LMC -->|io_routing routes| PHY

    INTERVAL -->|liest| PHYIN
    INTERVAL -->|publish_state alle 250ms| VLS
    VLS -->|wait_until in Sequenzen| SOR
    VLS -->|wait_until in Sequenzen| SCR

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

## 2. Sequence: Dach öffnen (`sequence_open_roof`)

Jeder Schritt läuft immer durch — "pass-through" wenn Feature nicht konfiguriert.

```mermaid
flowchart TD
    START(["Trigger: open_action\noder wall_open Button"])
    PRE["PRE: script.stop close-Sequenz + Impulse\nmotor_close/close_2 OFF\npower_h1/h2 OFF, siren OFF"]
    ESTOP{"estop_locked?"}
    ABORT_E(["ABORT\nalarm = E-STOP ACTIVE"])
    OPEN_Q{"status == OPEN?"}
    ABORT_O(["ABORT\nalready open"])
    U1{"cfg_unsafe_action ==\nprevent_open oder\nprevent_and_close?"}
    U2{"any unsafe_input\n1..4 armed?"}
    ABORT_U(["ABORT\nalarm = ERROR: Unsafe Condition!\nstatus = vorheriger Status"])
    SG{"H1: limit ODER\ntravel_time > 0?"}
    ABORT_SG(["ABORT\nalarm = ERROR: No Limit + No Travel Time!\nstatus = vorheriger Status"])
    SG2{"roof_mode != single:\nH2: limit ODER\ntravel_time > 0?"}
    ABORT_SG2(["ABORT\nalarm = ERROR: No Limit H2 + No Travel Time!\nstatus = vorheriger Status"])
    S3["STEP 3: Warnsirene\n(wenn cfg_enable_siren=ON)\ndelay warning_delay s\n→ 0s = sofortiger Pass-through"]
    S4["STEP 4\nroof_moving = true\neval_limit_open_h1\neval_limit_open_h2"]
    S5["STEP 5: start_motors_open\nstatus = Opening..."]
    S6["STEP 6: wait_until\nH1-limit UND H2-limit erreicht\n(single: nur H1)\noder Timeout"]
    S7["STEP 7: Stop\nmotor_open/open_2 OFF\npower_h1/h2 OFF"]
    E1{"Keine Limits\nkonfiguriert?"}
    E2{"combined_limit_open\n== true?"}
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
    U2 -->|ja| ABORT_U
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

## 3. Sequence: Dach schließen (`sequence_close_roof`)

Identisch zur Open-Sequenz mit zwei Unterschieden in STEP 1 und STEP 3.

```mermaid
flowchart TD
    START(["Trigger: close_action\noder wall_close Button"])
    PRE["PRE: script.stop open-Sequenz + Impulse\nmotor_open/open_2 OFF\npower_h1/h2 OFF, siren OFF"]
    ESTOP{"estop_locked?"}
    ABORT_E(["ABORT\nalarm = E-STOP ACTIVE"])
    CLOSED_Q{"status == CLOSED?"}
    ABORT_C(["ABORT\nalready closed"])
    MP{"cfg_require_parked\n== ON?"}
    MP2{"mount_parked\n== true?"}
    MP3{"Auto-Close (Watchdog) UND\ncfg_require_parked_auto_close\n== OFF?"}
    BYPASS(["weiter\nalarm = Auto-Close: Unsafe!\n(mount NOT parked)"])
    ABORT_MP(["ABORT\nalarm = ERROR: Mount Not Parked!\nstatus = vorheriger Status"])
    SG["STEP 2: Safety Guard\n(identisch zu OPEN\nbut für close limits/travel_time)"]
    S3["STEP 3: Warnsirene\n(identisch zu OPEN)"]
    S4["STEP 4\nroof_moving = true\neval_limit_close_h1\neval_limit_close_h2"]
    S5["STEP 5: start_motors_close\nstatus = Closing..."]
    S6["STEP 6: wait_until\nH1-limit UND H2-limit erreicht\noder Timeout"]
    S7["STEP 7: Stop\nmotor_close/close_2 OFF\npower_h1/h2 OFF"]
    E1{"Keine Limits\nkonfiguriert?"}
    E2{"combined_limit_close\n== true?"}
    OK(["status = CLOSED\nposition = 0.0"])
    ERR(["alarm = ERROR: Limit Not Reached!\nstatus = STOPPED"])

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
der jeweilige Zweig des Diagramms unten) und fünf **Hooks**, die Sequenzen und `stop_all_motors` aufrufen, ohne
den Antrieb zu kennen:

| Hook | Relais-Antrieb | Impuls-Antrieb |
|---|---|---|
| `drive_abort_open` / `drive_abort_close` | bricht `start_motors_*` ab (z. B. in der Stagger-Wartezeit) | zusätzlich die laufenden Impuls-Scripts dieser Richtung |
| `drive_prepare(new_dir)` | nichts | Stopp-Impuls, wenn der Antrieb in die Gegenrichtung läuft (siehe Abschnitt 12) |
| `drive_stop` | nichts | Stopp-Impuls für laufende Hälften (Stop, E-STOP) |
| `drive_finish` | nichts | vergisst die gemerkten Fahrtrichtungen (Ende einer Sequenz) |

`stop_all_motors` und die PRE-STEPs der Sequenzen rufen `drive_abort_*` auf: Ein Stopp während der
Stagger-Wartezeit bricht damit auch den Start der zweiten Hälfte ab (vorher lief `start_motors_*` nach dem Stopp
weiter und schaltete die zweite Hälfte an).

```mermaid
flowchart TD
    START(["start_motors_open"])
    CM{"drive?"}
    DR_H1["logical_power_h1 ON\ndelay: power_on_delay × 1000 ms\nlogical_motor_open ON"]
    IMP_H1["impulse_open_h1 ausführen\nwarte bis abgeschlossen"]
    STAG{"roof_mode ==\ndual_stagger?"}
    DELAY["delay: stagger_delay × 1000 ms"]
    H2CHECK{"roof_mode ==\nsingle?"}
    DONE1(["fertig\n(H2 übersprungen)"])
    CM2{"drive?"}
    DR_H2["logical_power_h2 ON\ndelay: power_on_delay × 1000 ms\nlogical_motor_open_2 ON"]
    IMP_H2["impulse_open_h2 ausführen\nwarte bis abgeschlossen"]
    DONE2(["fertig"])

    START --> CM
    CM -->|dual_relay| DR_H1
    CM -->|single_impulse\ndual_impulse| IMP_H1
    DR_H1 --> STAG
    IMP_H1 --> STAG
    STAG -->|ja| DELAY --> H2CHECK
    STAG -->|nein| H2CHECK
    H2CHECK -->|ja| DONE1
    H2CHECK -->|nein: dual_sync / dual_stagger| CM2
    CM2 -->|dual_relay| DR_H2
    CM2 -->|single_impulse\ndual_impulse| IMP_H2
    DR_H2 --> DONE2
    IMP_H2 --> DONE2
```

> `start_motors_close` ist identisch, aber mit `logical_motor_close` / `impulse_close_h1/h2`.

---

## 5. Motor-Modus: `dual_relay` (H-Brücke)

Motor bleibt EIN bis Schritt 7 der Hauptsequenz ihn abschaltet.
`power_relay` = optionales Schütz/Spannungsversorgung vor den Richtungsrelais.

```mermaid
sequenceDiagram
    participant Seq as sequence_open_roof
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

## 6. Motor-Modus: `single_impulse` / `dual_impulse`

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

**Unterschied `single_impulse` vs. `dual_impulse`:**

| Mode | `logical_motor_open` | `logical_motor_close` |
|---|---|---|
| `single_impulse` | → gleicher `phys_relay_X` (Toggle-Taste) | → gleicher `phys_relay_X` (Toggle-Taste) |
| `dual_impulse` | → eigener `phys_relay_X` (Open-Taste) | → eigener `phys_relay_Y` (Close-Taste) |

Die Logik selbst unterscheidet nicht zwischen den beiden Impulse-Modi — das ist reine I/O-Zuordnung via `cfg_motor_open` / `cfg_motor_close`.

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

## 8. Limit-Auswertung (`eval_limit_open/close_h1/h2`)

Läuft in STEP 4 (vor Motor-Start), STEP 8 (nach Motor-Stop) und kontinuierlich im 250ms-Interval.

```mermaid
flowchart LR
    P["logical_limit_open\n(primary)"]
    A["logical_limit_open_aux\n(aux)"]
    LOGIC{"limit_logic_open"}
    OUT1["combined_limit_open\n= primary"]
    OUT2["combined_limit_open\n= aux"]
    OUT3["combined_limit_open\n= primary OR aux"]
    OUT4["combined_limit_open\n= primary AND aux"]

    P --> LOGIC
    A --> LOGIC
    LOGIC -->|primary| OUT1
    LOGIC -->|aux| OUT2
    LOGIC -->|or| OUT3
    LOGIC -->|and| OUT4
```

> Gleiches Prinzip für `eval_limit_close_h1/h2` und alle H2-Varianten.
> Die Wait-Condition in Step 6 und das 250-ms-Interval verwenden dieselbe Funktion `roro_limit()`
> (`esphome-roro/core/roro_limits.h`), die Wait-Condition mit direkten Sensor-Reads statt Globals.
>
> **Nicht zugeordnete Schalter zählen nicht mit:** Ist der Aux-Schalter `none`, entscheidet allein der primäre
> Schalter (egal welche Logik); ist der primäre `none` und nur der Aux zugeordnet, entscheidet der Aux. Erst wenn
> beide zugeordnet sind, gilt die Logik `primary`/`aux`/`or`/`and`.

---

## 9. Unsafe Input: Arm/Cooldown Zustandsautomat

Wird im 250ms-Interval für jeden der 4 Unsafe-Inputs separat ausgeführt.
`raw` = aktueller Eingangszustand (nach NC-Inversion).

```mermaid
stateDiagram-v2
    [*] --> UNARMED

    UNARMED --> UNARMED : raw = false\narm_timer = 0
    UNARMED --> ARMING : raw = true\narm_timer += 0.25 s

    ARMING --> ARMING : raw = true\narm_timer < arm_delay\n(arm_timer += 0.25 s)
    ARMING --> UNARMED : raw = false\narm_timer = 0
    ARMING --> ARMED : arm_timer >= arm_delay\nsensor = true\ncooldown_timer = 0

    ARMED --> ARMED : raw = true\ncooldown_timer = 0
    ARMED --> COOLING : raw = false\ncooldown_timer += 0.25 s

    COOLING --> ARMED : raw = true\ncooldown_timer = 0
    COOLING --> COOLING : raw = false\ncooldown_timer < cooldown_delay\n(cooldown_timer += 0.25 s)
    COOLING --> UNARMED : cooldown_timer >= cooldown_delay\nsensor = false\narm_timer = 0
```

---

## 10. Auto-Close Watchdog (5s Interval)

```mermaid
flowchart TD
    TICK(["Alle 5 Sekunden"])
    A1{"cfg_unsafe_action ==\nauto_close ODER\nprevent_and_close?"}
    A2{"roof_moving == true ODER\nstatus = Pre-Check... / Warning...\n/ Opening... / Closing...?"}
    A3{"status?"}
    A4{"cfg_unknown_policy ==\ntreat_as_open?"}
    UCHK{"any unsafe_input_1..4\n== armed?"}
    SKIP(["überspringen"])
    AUTOCLOSE(["sequence_close_roof ausführen\nDanach alarm = Auto-Close: Unsafe!\n(nur wenn die Sequenz keinen Fehler-Alarm gesetzt hat)"])

    TICK --> A1
    A1 -->|nein| SKIP
    A1 -->|ja| A2
    A2 -->|ja| SKIP
    A2 -->|nein| A3
    A3 -->|OPEN| UCHK
    A3 -->|CLOSED| SKIP
    A3 -->|sonst: leer / INTERMEDIATE / STOPPED / ERROR| A4
    A4 -->|ignore| SKIP
    A4 -->|treat_as_open\n(Standard)| UCHK
    UCHK -->|nein| SKIP
    UCHK -->|ja| AUTOCLOSE
```

---

## 11. E-STOP Flow

```mermaid
flowchart TD
    INPUT(["phys_input_N\non_state (raw)"])
    HIP["handle_input_change N, raw\n(io_routing.yaml)"]
    ACT{"raw XOR NC-Schalter\n(Input N - Normally Closed)\n= aktiv?"}
    NOACT(["nicht aktiv: kein Effekt\n(Taster losgelassen /\nNC-Schleife geschlossen)"])
    ES{"cfg_estop ==\nphys_input_N?"}
    WB{"cfg_wall_open oder\nwall_close == phys_input_N?"}
    WBO(["sequence_open_roof\nauslösen"])
    WBC(["sequence_close_roof\nauslösen"])
    IGN(["kein Effekt"])
    ESTOP_ACT["estop_locked = true\nstop_all_motors\nalarm = E-STOP ACTIVE\nstatus = STOPPED"]
    LOCKED["Alle weiteren Open/Close-Anfragen\nblockiert (PRE-STEP-Check)"]
    RESET{"Reset E-STOP\nButton gedrückt?"}
    FREE{"E-STOP-Eingang\nnoch aktiv?\n(estop_input_active,\n250-ms-Abfrage)"}
    REFUSED(["Reset abgelehnt\nalarm = E-STOP ACTIVE:\nrelease the E-STOP first"])
    CLEARED(["estop_locked = false\nstatus = STOPPED\nNeuer Open/Close möglich"])

    INPUT --> HIP
    HIP --> ACT
    ACT -->|nein| NOACT
    ACT -->|ja| ES
    ES -->|ja| ESTOP_ACT
    ES -->|nein| WB
    WB -->|wall_open| WBO
    WB -->|wall_close| WBC
    WB -->|nein| IGN
    ESTOP_ACT --> LOCKED
    LOCKED --> RESET
    RESET --> FREE
    FREE -->|ja| REFUSED
    FREE -->|nein| CLEARED
```

> **NC-Verdrahtung:** Mit "Input N - Normally Closed" gilt der Eingang als betätigt, wenn die Schleife **öffnet**
> (Taster gedrückt, Drahtbruch oder beim Booten bereits offene Schleife). Ausgewertet wird der Wechsel in den
> aktiven Zustand; die Entprellung (`delayed_on`) wirkt nur beim Einschalten des rohen Eingangs, das Öffnen einer
> NC-Schleife wird also sofort erkannt. Nach dem Stopp folgt der Status wieder den Endschaltern (Abschnitt 13), der
> Grund bleibt im Alarm (`E-STOP ACTIVE`), bis eine Sequenz ihn löscht.

---

## 12. `stop_all_motors`

Aufgerufen von: Cover-Stop-Action, E-STOP Handler, PRE-STEP der Sequenzen (Gegenseite abbrechen).

```mermaid
flowchart TD
    START(["stop_all_motors"])
    SCRIPTS["script.stop:\nsequence_open_roof\nsequence_close_roof\nsequence_warning_siren\nHooks drive_abort_open / drive_abort_close\n(start_motors_*, bei Impuls auch impulse_*)"]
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
| PRE-STEP von `sequence_open_roof` | 1 | Impuls nur, wenn die Hälfte **schließt** |
| PRE-STEP von `sequence_close_roof` | -1 | Impuls nur, wenn die Hälfte **öffnet** |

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
    LIM_C{"combined_limit_close H1\n(dual: UND H2) == true?"}
    POS0(["position = CLOSED = 0.0\nstatus = CLOSED (falls anders)"])
    LIM_O{"combined_limit_open H1\n(dual: UND H2) == true?"}
    POS1(["position = OPEN = 1.0\nstatus = OPEN (falls anders)"])
    NOLIM_C{"Keine Close-Limits\nkonfiguriert UND\nstatus == CLOSED?"}
    NOLIM_O{"Keine Open-Limits\nkonfiguriert UND\nstatus == OPEN?"}
    DRIFT{"Drift-Erkennung:\nStatus war OPEN/CLOSED\naber kein Limit aktiv"}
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
> Override-Buttons ("Mark Roof as OPEN/CLOSED") wirken deshalb nur ohne Endschalter. Ohne Endschalter lässt sich der
> Zustand nach einem Neustart nicht ermitteln (Status "INTERMEDIATE"), dann entscheidet `cfg_unknown_policy`.
>
> **Beruhigungszeit:** Die Endschalter werden nur alle 250 ms abgefragt und zeigen direkt nach einem Stopp noch die
> alte Position. Deshalb wertet das Lambda 600 ms nach jedem `stop_all_motors` (und in den ersten 600 ms nach dem
> Booten) weder den Status noch eine Drift aus. Ein Drift-Hinweis ersetzt außerdem nie den Alarm `E-STOP ACTIVE`.
>
> **"STOPPED" ist nur ein Übergangsstatus:** Steht das Dach nach einem Stopp nicht auf einem Endschalter, macht das
> Lambda sofort "INTERMEDIATE" daraus; steht es auf einem, den passenden Endstatus.

---

## Konfigurationsmatrix: Unterstützte Kombinationen

| `roof_mode` | `drive` | H1 Relais | H2 Relais | Impulse | Power Relay |
|---|---|---|---|---|---|
| single | dual_relay | open + close | — | — | optional |
| single | single_impulse | toggle (open=close) | — | ja | optional |
| single | dual_impulse | open + close | — | ja | optional |
| dual_sync | dual_relay | open + close | open_2 + close_2 | — | optional ×2 |
| dual_sync | single_impulse | toggle (open=close) | toggle (open_2=close_2) | ja | optional ×2 |
| dual_sync | dual_impulse | open + close | open_2 + close_2 | ja | optional ×2 |
| dual_stagger | dual_relay | open + close | open_2 + close_2 | — | optional ×2 |
| dual_stagger | single_impulse | toggle | toggle | ja | optional ×2 |
| dual_stagger | dual_impulse | open + close | open_2 + close_2 | ja | optional ×2 |
