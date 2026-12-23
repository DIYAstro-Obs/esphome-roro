# Observatory Roof Controller — Logic Documentation

Derived from `esphome-roro/core/logic_observatory.yaml`, the drive modules `drive_*.yaml`, `boot.yaml`, the C++ helpers `roro_*.h` and the slot files in `esphome-roro/core/slots/`.

---

## 1. System architecture

The wiring (which relay / which input is used for what) is in `esphome-roro/config/roro-config.yaml` and is
**fixed at compile time**. Every function has a slot file in `esphome-roro/core/slots/`: if a relay or input is
assigned, the slot attaches its object (`logical_limit_*`, `motor_relay_*`, `unsafe_input_N`, ...) to
`phys_relay_N` / `phys_input_N`; if it is `none`, the slot creates a **stand-in** without an entity in Home Assistant
that does nothing or never reports anything (wall buttons and auxiliary switches, which the logic does not reference,
get nothing at all). The logic therefore never asks whether something is wired and **never** references
`phys_relay_*` or `phys_input_*` directly. It knows what is wired only as constants (`roro_has_*` in
`roro_config.h`, e.g. for "limit switch present?").

The numbers in `roro-config.yaml` are the labels printed on the board, starting at 1 (KC868-A8: relays 1–8, D1–D8;
KC868-A16: Y01–Y16, X01–X16; ESP32 Relay X2: relays 1–2, inputs 1–4). The boards count from 0 internally: a slot
attaches to `phys_relay_(number − 1)` or `phys_input_(number − 1)`.

**Two drives per half:** The logic switches `logical_motor_open` etc.; this is an internal pair
(`slots/motor_pair.yaml`) that switches the first drive (`motor_relay_open`, entity "Motor Open") and the second
(`motor_relay_open_aux`, entity "Motor Open Aux", from `relay_open_aux_h1`) together. Without a second drive its
switch is a stand-in. The manual switches in HA are the individual drives, each with its own interlock against its
opposite direction.

**Manual switches and power relay:** `slots/motor.yaml` creates two switches per direction and drive: the internal
relay `motor_relay_open` (the logic switches it through the pair, with the interlock) and the visible manual switch
`motor_relay_open_manual` (entity "Motor Open"), whose state is the relay. Like a sequence, the manual switch first
switches on the power relay of its half (`logical_power_hN`), waits `Power Relay Delay` (`cfg_power_relay_delay`) and
then switches the relay, provided the power relay is still on (otherwise Stop, the E-STOP or the idle check has
switched it off). A half without a power relay, or with one that is already on, switches the relay at once. When it
is switched off, it starts `manual_power_off` (mode restart): after the same delay the power relay of a half goes off
if no motor relay of the half is on any more and no sequence runs; a shared power relay (`roro_power_shared`,
`relay_power_h2 = relay_power_h1`) waits for both halves. Switching on a manual switch and `stop_all_motors` stop the
script.
After the start the manual switch waits (two `wait_until`) until its limit switch is free and then reports the end,
and then switches itself off (relay off, `manual_power_off`). Which limit switch counts is decided by
`roro_manual_limit` (`roro_limits.h`): with one drive per half, the limit of the half according to `limit_logic`; with
two drives, the drive's own switch (first drive: primary, second: aux) if it is wired, otherwise the limit of the
half. Only the change counts: a limit switch that already reports the end at the start (e.g. a stuck one) does not
stop the manual switch. If the relay goes off earlier (switched off, Stop, E-STOP, a sequence, the opposite
direction), the wait ends.

```mermaid
flowchart TB
    HA["Home Assistant\ncover_observatory_roof"]
    WB["Wall button slots\nwall_open / wall_close\n(on_press)"]
    ES["E-STOP slot\n(on_press, also at boot)"]
    SOR["sequence_move (open)"]
    SCR["sequence_move (close)"]
    SAM["stop_all_motors"]
    EST["estop_triggered"]
    SMO["start_motors_open"]
    SMC["start_motors_close"]
    DRV["Drive module\ndrive_relay / drive_impulse\n(hooks drive_*)"]
    LM["logical_motor_*\nlogical_power_h1/h2\nlogical_siren, aux_switch_N\n(relay slots)"]
    PHY["phys_relay_0..N"]
    PHYIN["phys_input_0..N"]
    LIM["Input slots (copy sensors,\nNC inversion when copying)\nlogical_limit_*, unsafe_input_N,\nmount_parked, logical_estop"]
    WATCHDOG["unsafe_while_open\n(watchdog 5s + on arming)\nunsafe_armed (Unsafe While Opening)"]

    HA -->|open_action| SOR
    HA -->|close_action| SCR
    HA -->|stop_action| SAM
    WB -->|at once on press| SOR
    WB --> SCR
    ES --> EST --> SAM

    SOR --> SMO
    SCR --> SMC
    SMO --> DRV
    SMC --> DRV
    DRV --> LM
    LM --> PHY

    PHYIN -->|follows every change| LIM
    LIM -->|direct reads in sequences,\nwatchdog and cover| SOR
    LIM --> SCR

    WATCHDOG -->|unsafe + not CLOSED| SCR
```

### Roof state (Enum)

The state of the roof is **one explicit value**: the global `roof_state` (enum `RoofState` in `esphome-roro/core/roro_state.h`).
Only the script `set_roof_state` sets the text sensor "Observatory Status", from this value
(`roro_state_text()`); the logic compares `RS_*` constants and never texts.

| Enum | Status text | Meaning |
|---|---|---|
| `RS_UNKNOWN` | (empty) | nothing known yet (after boot) |
| `RS_CLOSED` / `RS_OPEN` | `CLOSED` / `OPEN` | the roof stands on its limit switch, or a sequence ended successfully |
| `RS_INTERMEDIATE` | `INTERMEDIATE` | on no limit switch (stopped, moved by hand, unknown without limit switches), or an open and a close switch of one half are on at the same time |
| `RS_PRECHECK` `RS_WARNING` `RS_OPENING` `RS_CLOSING` | `Pre-Check...` `Warning...` `Opening...` `Closing...` | a sequence is running (`roro_state_is_sequence()`) |
| `RS_STOPPED` | `STOPPED` | transient after a stop or error, becomes INTERMEDIATE or OPEN/CLOSED |

### Movements in the log

With `log_level: INFO` (or `DEBUG`) every movement is in the log: who asked for it, its start, and its end with the
reason and the time it ran.

```text
[I][input]: Cover command: open
[I][roof]: Opening started
[I][roof]: Opening finished after 29.2 s: limit reached
```

| Line | Written by |
|---|---|
| `Cover command: open` / `close` / `stop`, `Wall button OPEN pressed` | the caller (Home Assistant, ASCOM Alpaca and the web interface use the cover) |
| `Opening started`, `Closing started (automatic close: unsafe condition)` | STEP 4 of `sequence_move`, after the checks and the warning time |
| `Opening finished after 29.2 s: limit reached` or `: travel time over (no limit switch)` | STEP 8 |
| `Opening stopped after 35.0 s: limit not reached within the travel time` (warning) | STEP 8 |
| `Opening stopped after 3.1 s: the roof reverses` | PRE-STEP of the new direction |
| `Opening stopped after 3.1 s`, `Opening cancelled before the motors started` | `stop_all_motors`; the line before it is the reason (stop command, E-STOP, limit switch, unsafe input) |
| `Opening refused: ...` (warning), `Opening not needed: the roof is already OPEN`, `Opening already runs: request ignored` | a command that starts no movement |
| `Motor Open: switched on by hand` / `switched off by hand` / `limit reached, switched off` | the manual motor switches |

The time counts from STEP 4 until the motors are switched off, so it includes the power relay delay and the stagger
delay of the start. The line about the end of a movement is written after its motors are off. The log only reports,
no decision depends on it.

---

## 2. Sequence: open the roof (`sequence_move`, `dir = 1`)

Opening and closing are **one** script (`sequence_move`, parameters `dir`: 1 open, -1 close, and `auto_close`). It is always called through `request_move`: the direction that is already running is ignored, the other direction replaces the running sequence (mode `restart`). Only STEP 1 and the direction of the motors, limit switches and travel times differ.

Every step always runs: a feature that is not configured is a "pass-through".

```mermaid
flowchart TD
    START(["Trigger: open_action\nor wall_open button"])
    PRE["PRE: drive_abort_close\nstop siren script, release_check_h1/h2\ndrive_prepare(1) (impulse: stop pulse)\nmotor_close/close_2 OFF\npower_h1/h2 OFF, siren OFF\nif a close relay was on: wait 300 ms"]
    ESTOP{"estop_locked or\nlimit switch conflict?"}
    ABORT_E(["ABORT\nalarm = E-STOP ACTIVE\nor conflict text (no CLEAR before)"])
    OPEN_Q{"alarm = CLEAR\nstatus == OPEN?"}
    ABORT_O(["ABORT\nalready open"])
    U1{"Unsafe Before Opening\n== prevent?"}
    U2{"any unsafe_input\n1..4 armed?\n(not wired: never)"}
    UO{"Unsafe Inputs\nOverride on?"}
    LOG_UO(["continue\nlog: opening despite an armed unsafe input"])
    ABORT_U(["ABORT\nalarm = ERROR: Unsafe Condition!\nstatus = previous status"])
    SG{"H1: open limit switch wired\nOR travel_time > 0?"}
    ABORT_SG(["ABORT\nalarm = ERROR: No Limit + No Travel Time!\nstatus = previous status"])
    SG2{"roof_mode != single:\nH2: open limit switch wired\nOR travel_time > 0?"}
    ABORT_SG2(["ABORT\nalarm = ERROR: No Limit H2 + No Travel Time!\nstatus = previous status"])
    S3["STEP 3: warning siren\nstatus = Warning...\nsiren if cfg_enable_siren=ON\ndelay warning_delay s\n→ 0s = instant pass-through\ncover reports Opening from here"]
    S4["STEP 4\nroof_moving = true"]
    S5["STEP 5: start_motors_open\nstatus = Opening..."]
    S6["STEP 6: wait_until\nH1 limit AND H2 limit reached\n(single: H1 only)\nor timeout"]
    S7["STEP 7: stop\ndrive_finish, stop release_check_h1/h2\nmotor_open/open_2 OFF\nafter Power Relay Delay:\npower_h1/h2 OFF"]
    E1{"No limits\nconfigured?"}
    E2{"open limit\n(roro_limit_open_h1/h2)\n== true?"}
    OK(["status = OPEN\nposition = 1.0"])
    ERR(["alarm = ERROR: Limit Not Reached!\nstatus = STOPPED"])

    START --> PRE --> ESTOP
    ESTOP -->|yes| ABORT_E
    ESTOP -->|no| OPEN_Q
    OPEN_Q -->|yes| ABORT_O
    OPEN_Q -->|no| U1
    U1 -->|no| SG
    U1 -->|yes| U2
    U2 -->|no| SG
    U2 -->|yes| UO
    UO -->|yes| LOG_UO
    LOG_UO --> SG
    UO -->|no| ABORT_U
    SG -->|no| ABORT_SG
    SG -->|yes| SG2
    SG2 -->|no| ABORT_SG2
    SG2 -->|yes or single| S3
    S3 --> S4 --> S5 --> S6 --> S7
    S7 --> E1
    E1 -->|yes: timeout = success| OK
    E1 -->|no| E2
    E2 -->|yes| OK
    E2 -->|no| ERR
```

> **Cover from STEP 3:** Once the checks have passed, the sequence publishes the cover with `current_operation`
> OPENING (CLOSING when closing), so already during the warning time and not only with the motor start. Home
> Assistant and the ASCOM Alpaca Dome thus see at once that the command was accepted. `stop_all_motors` sets
> `IDLE`; if a sequence aborts in the checks, nothing is published.
>
> **Status on abort:** Before the checks (STEP 1 and 2) the sequence remembers the current status
> (`state_before_check`) and sets "Pre-Check...". If it aborts in these steps, it writes the previous
> status back. The reason is only in the alarm (`Alarm Status`). So the status never hangs on "Pre-Check..."
> and the auto-close watchdog keeps seeing the real roof state.

### Timeout calculation (Step 6 — OPEN)

| `roof_mode` | Timeout of Step 6 |
|---|---|
| `single` | `travel_time_open_h1` |
| `dual_sync` | `max(t_h1, t_h2)`, at least 5 s |
| `dual_stagger` | `max(t_h1 − stagger_delay, t_h2)`, at least 5 s |

> The `stagger_delay` has already elapsed in `start_motors` (Step 5). Step 6 only measures the remaining time.

---

## 3. Sequence: close the roof (`sequence_move`, `dir = -1`)

Identical to the open sequence, in the close direction, except for STEP 1: it checks the mount instead of the unsafe
inputs. An automatic close (`auto_close`, from `Unsafe While Open` or `Unsafe While Opening: close`) starts with the
alarm `Auto-Close: Unsafe!` instead of `CLEAR`, and if it ends with `ERROR: Limit Not Reached!` it sets `drive_fault`.

```mermaid
flowchart TD
    START(["Trigger: close_action\nor wall_close button"])
    PRE["PRE: drive_abort_open\nstop siren script, release_check_h1/h2\ndrive_prepare(-1) (impulse: stop pulse)\nmotor_open/open_2 OFF\npower_h1/h2 OFF, siren OFF\nif an open relay was on: wait 300 ms"]
    ESTOP{"estop_locked or\nlimit switch conflict?"}
    ABORT_E(["ABORT\nalarm = E-STOP ACTIVE\nor conflict text (no CLEAR before)"])
    CLOSED_Q{"alarm = CLEAR\n(automatic: Auto-Close: Unsafe!)\nstatus == CLOSED?"}
    ABORT_C(["ABORT\nalready closed"])
    MP{"cfg_require_parked\n== ON?"}
    MP2{"mount_parked\n== true?"}
    MP3{"automatic close (auto_close) AND\ncfg_require_parked_auto_close\n== OFF?"}
    BYPASS(["continue\nalarm = Auto-Close: Unsafe!\n(mount NOT parked)"])
    ABORT_MP(["ABORT\nalarm = ERROR: Mount Not Parked!\nstatus = previous status"])
    SG["STEP 2: Safety Guard\n(as for OPEN,\nwith the close limits / travel times)"]
    S3["STEP 3: warning siren\n(as for OPEN)"]
    S4["STEP 4\nroof_moving = true"]
    S5["STEP 5: start_motors_close\nstatus = Closing..."]
    S6["STEP 6: wait_until\nH1 limit AND H2 limit reached\nor timeout"]
    S7["STEP 7: stop\ndrive_finish, stop release_check_h1/h2\nmotor_close/close_2 OFF\nafter Power Relay Delay:\npower_h1/h2 OFF"]
    E1{"No limits\nconfigured?"}
    E2{"close limit\n(roro_limit_close_h1/h2)\n== true?"}
    OK(["status = CLOSED\nposition = 0.0"])
    ERR(["alarm = ERROR: Limit Not Reached!\nstatus = STOPPED\nauto-close: drive_fault = true"])

    START --> PRE --> ESTOP
    ESTOP -->|yes| ABORT_E
    ESTOP -->|no| CLOSED_Q
    CLOSED_Q -->|yes| ABORT_C
    CLOSED_Q -->|no| MP
    MP -->|no| SG
    MP -->|yes| MP2
    MP2 -->|yes| SG
    MP2 -->|no| MP3
    MP3 -->|yes| BYPASS
    MP3 -->|no| ABORT_MP
    BYPASS --> SG
    SG --> S3 --> S4 --> S5 --> S6 --> S7
    S7 --> E1
    E1 -->|yes: timeout = success| OK
    E1 -->|no| E2
    E2 -->|yes| OK
    E2 -->|no| ERR
```

---

## 4. Sub-sequence: `start_motors_open` / `start_motors_close`

The drive is a **module** that `roro.yaml` includes by file name, from the key `drive: relay | impulse` in
`roro-config.yaml`: `esphome-roro/core/drive_relay.yaml` or `drive_impulse.yaml`. Both define
`start_motors_open/close` (only the respective branch of the diagram below) and six **hooks** that the sequences and
`stop_all_motors` call without knowing the drive:

| Hook | Relay drive | Impulse drive |
|---|---|---|
| `drive_abort_open` / `drive_abort_close` | aborts `start_motors_*` (e.g. in the stagger delay) | also the running impulse scripts of this direction |
| `drive_prepare(new_dir)` | nothing | stop pulse if the drive runs in the opposite direction (see section 12) |
| `drive_stop` | nothing | stop pulse for running halves (Stop, E-STOP) |
| `drive_finish` | nothing | forgets the remembered travel directions (end of a sequence) |
| `drive_not_moving(half)` | nothing | forgets the travel direction of the half whose limit switch did not release (no stop pulse, it would start the drive) |

Both modules also start `release_check_h1` / `h2` (section 8) as soon as the drive of a half starts.

`stop_all_motors` (both directions) and the PRE-STEP of a sequence (the opposite direction) call `drive_abort_*`: a
stop during the stagger delay thus also aborts the start of the second half (before, `start_motors_*` ran on after
the stop and switched the second half on).

```mermaid
flowchart TD
    START(["start_motors_open"])
    CM{"drive (module)?"}
    DR_H1["logical_power_h1 ON\ndelay: Power Relay Delay\nlogical_motor_open ON"]
    IMP_H1["run impulse_open_h1\nwait until finished"]
    STAG{"roof_mode ==\ndual_stagger?"}
    DELAY["delay: stagger_delay × 1000 ms"]
    H2CHECK{"roof_mode ==\nsingle?"}
    DONE1(["done\n(H2 skipped)"])
    CM2{"drive (module)?"}
    DR_H2["logical_power_h2 ON\ndelay: Power Relay Delay\nlogical_motor_open_2 ON"]
    IMP_H2["run impulse_open_h2\nwait until finished"]
    DONE2(["done"])

    START --> CM
    CM -->|relay| DR_H1
    CM -->|impulse| IMP_H1
    DR_H1 --> STAG
    IMP_H1 --> STAG
    STAG -->|yes| DELAY --> H2CHECK
    STAG -->|no| H2CHECK
    H2CHECK -->|yes| DONE1
    H2CHECK -->|no: dual_sync / dual_stagger| CM2
    CM2 -->|relay| DR_H2
    CM2 -->|impulse| IMP_H2
    DR_H2 --> DONE2
    IMP_H2 --> DONE2
```

> `start_motors_close` is identical, but with `logical_motor_close` / `impulse_close_h1/h2`.
> The power relay delay is only waited for on a half that has `relay_power_hN` wired (`roro_has_power_hN`).

---

## 5. Drive `relay` (H-bridge)

The motor stays ON until step 7 of the main sequence (or `stop_all_motors`) switches it off.
`power_relay` = optional contactor / power supply in front of the direction relays.

```mermaid
sequenceDiagram
    participant Seq as sequence_move
    participant PH1 as logical_power_h1
    participant MO as logical_motor_open
    participant R as phys_relay_X

    Note over Seq: STEP 5: start_motors_open
    Seq->>PH1: turn_on
    PH1->>R: turn_on (power relay)
    Note over Seq: delay Power Relay Delay
    Seq->>MO: turn_on
    MO->>R: turn_on (open relay)
    Note over Seq: STEP 6: wait_until limit OR timeout
    Note over Seq: STEP 7: stop
    Seq->>MO: turn_off
    MO->>R: turn_off
    Note over Seq: delay Power Relay Delay
    Seq->>PH1: turn_off
    PH1->>R: turn_off
```

---

## 6. Drive `impulse` (pulse pair and toggle)

The motor only gets a short pulse. The motor then runs by its own mechanism
(garage door controller) and stops by itself at the end stop.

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
    Note over IMP: delay Power Relay Delay
    IMP->>MO: turn_on
    MO->>R: turn_on (direction relay)
    Note over IMP: delay impulse_duration_h1 ms (100–2000 ms)
    IMP->>MO: turn_off
    MO->>R: turn_off
    IMP->>PH1: turn_off
    PH1->>R: turn_off
    Note over Seq: wait_until impulse_open_h1 finished
    Note over Seq: Then: STEP 6 waits for the limit switch
```

**Pulse pair vs. toggle:**

| Wiring | `logical_motor_open` | `logical_motor_close` |
|---|---|---|
| Toggle: `relay_open_hN == relay_close_hN` | → same `phys_relay_X` (toggle button) | → same `phys_relay_X` (toggle button) |
| Pair: `relay_open_hN != relay_close_hN` | → own `phys_relay_X` (open button) | → own `phys_relay_Y` (close button) |

The logic itself does not distinguish between the two: it is pure wiring in `roro-config.yaml`. A toggle is only allowed with `drive: impulse` (otherwise `checks.yaml` stops the build).

---

## 7. Roof mode: `single` vs. `dual_sync` vs. `dual_stagger`

```mermaid
flowchart LR
    subgraph single ["roof_mode = single"]
        s1["Start H1 motor"]
        s2["Wait for H1 limit\nTimeout: t_h1"]
        s1 --> s2
    end

    subgraph dual_sync ["roof_mode = dual_sync"]
        d1["Start H1 motor"]
        d2["Start H2 motor\n(right after H1)"]
        d3["Wait for H1 AND H2 limit\nTimeout: max(t_h1, t_h2), min. 5s"]
        d1 --> d2 --> d3
    end

    subgraph dual_stagger ["roof_mode = dual_stagger"]
        t1["Start H1 motor"]
        t2["delay: stagger_delay s"]
        t3["Start H2 motor"]
        t4["Wait for H1 AND H2 limit\nTimeout: max(t_h1 − stagger, t_h2), min. 5s"]
        t1 --> t2 --> t3 --> t4
    end
```

---

## 8. Limit evaluation (`roro_limit_open_h1` etc.)

No polling and no cached values: the limit sensors (`logical_limit_*`) are `copy` sensors of the inputs and follow
every change at once (inverted with `nc_inputs`). Whoever needs the state (sequences STEP 6 and 8, cover lambda, stop
pulse, manual switches) computes it with the functions from `roro_limits.h` directly from the sensor values, so always
with the current state.

```mermaid
flowchart LR
    P["logical_limit_open\n(primary)"]
    A["logical_limit_open_aux\n(aux)"]
    LOGIC{"limit_logic_open"}
    OUT1["open limit\n= primary"]
    OUT2["open limit\n= aux"]
    OUT3["open limit\n= primary OR aux"]
    OUT4["open limit\n= primary AND aux"]

    P --> LOGIC
    A --> LOGIC
    LOGIC -->|primary| OUT1
    LOGIC -->|aux| OUT2
    LOGIC -->|or| OUT3
    LOGIC -->|and| OUT4
```

> The same principle applies to `roro_limit_close_h1` and all H2 variants, all through `roro_limit()`
> (`esphome-roro/core/roro_limits.h`).
>
> **Unwired switches do not take part:** If the aux switch is `none`, the primary switch alone decides (whatever the
> logic); if the primary is `none` and only the aux is wired, the aux decides. Only when both are wired does the logic
> `primary`/`aux`/`or`/`and` apply. An unwired switch is a stand-in that never reports "at the limit".

### Limit switch monitoring

Three checks complement the travel time timeout (STEP 6/8):

- **Release (`release_check_h1` / `h2`):** The drive module starts the script as soon as the drive of a half
  starts (relay on or start pulse). It remembers which switches of the start position are on (opening: the
  close switches; bit 1 primary, bit 2 aux in `release_mask_h*`) and waits `Limit Release Time`
  (`cfg_limit_release_time`, 0 = no check) for them to release. If one stays on: `drive_fault = true`, hook
  `drive_not_moving(half)` (impulse drive: no stop pulse for the half that did not start), `stop_all_motors`, alarm
  `ERROR: <switch> Not Released!` (not while the E-STOP lock is set). The watchdog starts no automatic movement while
  `drive_fault` is set; `request_move` without `auto_close` (cover, wall button) and a reboot clear it. The script is
  stopped by `stop_all_motors`, in the PRE-STEP and in STEP 7. An automatic close that ends with `Limit Not Reached`
  sets `drive_fault` as well (STEP 8).
- **Open and close at the same time (`limits_changed`):** Every wired limit switch calls `limits_changed` on every
  change (and with its first state after boot). If an open and a close switch of the same half are on, the half is
  in `limit_conflict` (0 = none, otherwise the half). A running sequence stops, the alarm shows
  `ERROR: Limit Open and Close Active!` (with two halves `ERROR: Limit Open and Close Active (Half N)!`; not while the
  E-STOP lock is set), the PRE-STEP refuses every movement, the cover lambda reports `INTERMEDIATE` (position unknown).
- **Change while idle (`limits_changed`, `drive: relay` only):** If a switch changes although no sequence runs and
  no motor switch is on, motors and power relays go off, alarm `ERROR: <switch> Changed While Idle!` (not while the
  E-STOP lock is set). Not in the first 5 s after boot (`boot_ms`), not in the 3 s after a movement (`last_motion_ms`,
  a 250 ms interval) and not on the change that ends a conflict. The drift warning of the cover lambda does not
  overwrite an `ERROR` alarm.

---

## 9. Unsafe input: arm/cooldown

Every wired unsafe input (`input_unsafe_N`) is a `copy` sensor with two time filters; the sensor
`Unsafe Input N` shows the **armed** state. `raw` = input after NC inversion.

* `delayed_on` = `Unsafe N Arm Delay`: `raw` has to be active **without interruption** for this time before the sensor becomes `true`.
  If `raw` drops earlier, the time starts again.
* `delayed_off` = `Unsafe N Cooldown`: after `raw` drops, the sensor stays `true` for this time; if `raw` returns,
  the time starts again.

```mermaid
stateDiagram-v2
    [*] --> UNARMED

    UNARMED --> UNARMED : raw = false
    UNARMED --> ARMING : raw = true\ntimer arm_delay starts

    ARMING --> UNARMED : raw = false\ntimer discarded
    ARMING --> ARMED : arm_delay elapsed\nsensor = true

    ARMED --> ARMED : raw = true
    ARMED --> COOLING : raw = false\ntimer cooldown starts

    COOLING --> ARMED : raw = true\ntimer discarded
    COOLING --> UNARMED : cooldown elapsed\nsensor = false
```

> The delays are operating values and are read again on every signal change. After boot the sensor reports `false`
> ("not armed") at once instead of "unknown"; a signal that is already active at boot becomes armed after the arm delay.
> An unwired input is a stand-in that never becomes armed.

**Override** (`core/slots/unsafe_override.yaml`, only with at least one wired unsafe input): While the switch
`Unsafe Inputs Override` is on, STEP 1 (opening), `unsafe_armed` and the watchdog ignore the armed inputs; the sensors
keep showing the real state, and the E-STOP, the limit switch checks and Mount Parked still apply. Switching it on sets
the end (`millis()` + `Unsafe Override Duration` in minutes); an interval of 1 s then switches it off and counts
`Unsafe Override Remaining` down (published only when it changes). A changed duration applies from the next
switch-on. After a restart it is off (`ALWAYS_OFF`). `Alarm Status` is left alone, because safety rules on
"not `CLEAR`" would otherwise report unsafe for the whole time. In the simulation one minute is one second
(build flag `RORO_MINUTE_MS`).

---

## 10. Unsafe: while opening and while the roof stands

Three selects (`core/slots/cfg_unsafe.yaml`, only with at least one wired unsafe input, otherwise internal
stand-ins with the default) say what an armed input does:

| Select | Options (default first) | Where |
|---|---|---|
| `Unsafe Before Opening` | `allow`, `prevent` | STEP 1 of the open sequence (section 2) |
| `Unsafe While Opening` | `continue`, `stop`, `close` | `unsafe_armed`, on arming during an open sequence |
| `Unsafe While Open` | `nothing`, `close`, `close_if_fully_open` | `unsafe_while_open`, every 5 s and on arming |

Every unsafe input calls `unsafe_armed` when it becomes armed (`on_press` after the arm delay, `slots/unsafe.yaml`).
Only the arming counts: an input that was armed already when the opening started does not turn the roof back
(`Unsafe Before Opening: allow` let it open).

```mermaid
flowchart TD
    ARM(["unsafe_input_N becomes armed"])
    OV{"Unsafe Inputs\nOverride on?"}
    SEQ{"sequence_move running\nAND seq_dir > 0?"}
    ACT{"Unsafe While Opening?"}
    MOV{"roof_moving?\n(motors running)"}
    CONT(["on to OPEN\n(then Unsafe While Open)"])
    STOP(["stop_all_motors\nalarm = ERROR: Unsafe Condition!"])
    REV(["request_move(close, auto_close)\nPRE-STEP reverses (300 ms)\nalarm = Auto-Close: Unsafe!"])
    CANCEL(["unsafe_cancel_opening:\nstop sequence + siren,\nstatus = before the pre-check,\nalarm = ERROR: Unsafe Condition!"])
    WASC{"close AND roof was\nnot CLOSED?"}
    WO(["unsafe_while_open\ncheck at once"])
    NOP(["nothing"])

    ARM --> OV
    OV -->|yes| NOP
    OV -->|no| SEQ
    SEQ -->|no| WO
    SEQ -->|yes| ACT
    ACT -->|continue| CONT
    ACT -->|stop / close| MOV
    MOV -->|yes, stop| STOP
    MOV -->|yes, close| REV
    MOV -->|no: pre-check / warning time| CANCEL
    CANCEL --> WASC
    WASC -->|yes| REV
    WASC -->|no| NOP
```

`unsafe_while_open` (watchdog every 5 s, and at once from `unsafe_armed`):

```mermaid
flowchart TD
    TICK(["every 5 seconds\nor on arming"])
    A1{"Unsafe While Open\n== nothing?"}
    A1B{"Unsafe Inputs Override on,\ndrive_fault (limit switch not released,\nauto-close did not arrive),\nestop_locked or limit_conflict?"}
    A2{"roof_moving, sequence_move running\nOR status = Pre-Check... / Warning...\n/ Opening... / Closing...?"}
    A2M{"a motor relay on?\n(manual switch Motor Open/Close)"}
    A3{"status?"}
    A4{"Unsafe While Open\n== close?"}
    UCHK{"any unsafe_input_1..4\n== armed?"}
    SKIP(["skip"])
    AUTOCLOSE(["run request_move(close, auto_close)\n(the sequence sets alarm = Auto-Close: Unsafe!,\nan error of the checks replaces it)"])

    TICK --> A1
    A1 -->|yes| SKIP
    A1 -->|no| A1B
    A1B -->|yes| SKIP
    A1B -->|no| A2
    A2 -->|yes| SKIP
    A2 -->|no| A2M
    A2M -->|yes| SKIP
    A2M -->|no| A3
    A3 -->|OPEN| UCHK
    A3 -->|CLOSED| SKIP
    A3 -->|otherwise: empty / INTERMEDIATE / STOPPED| A4
    A4 -->|no: close_if_fully_open| SKIP
    A4 -->|yes| UCHK
    UCHK -->|no| SKIP
    UCHK -->|yes| AUTOCLOSE
```

> The manual switches `Motor Open/Close` bypass the unsafe inputs (README, "Manual override"): while a motor relay
> is on outside a sequence, `unsafe_while_open` does not act; after it is switched off, the next 5 s tick checks.

---

## 11. E-STOP flow and wall buttons

E-STOP and wall buttons are `copy` sensors of their inputs (inverted with `nc_inputs`, so "active" always means
"pressed"). They react at once to the change to the active state (`on_press`), not only after a
polling cycle.

```mermaid
flowchart TD
    ESIN(["logical_estop\nbecomes active\n(also at boot)"])
    WBIN(["wall button becomes active\n(only in operation, not at boot)"])
    WBO(["trigger\nrequest_move(open)"])
    WBC(["trigger\nrequest_move(close)"])
    ESTOP_ACT["estop_triggered:\nestop_locked = true\nstop_all_motors\nalarm = E-STOP ACTIVE\nstatus = STOPPED"]
    LOCKED["All further open/close requests\nblocked (PRE-STEP check)"]
    RESET{"Reset E-STOP Lockout\nbutton pressed?"}
    FREE{"E-STOP input\nstill active?\n(logical_estop.state)"}
    REFUSED(["reset refused\nalarm = E-STOP ACTIVE:\nrelease the E-STOP first"])
    CLEARED(["estop_locked = false\nstatus = STOPPED\nnew open/close possible"])

    ESIN --> ESTOP_ACT
    ESTOP_ACT --> LOCKED
    LOCKED --> RESET
    RESET --> FREE
    FREE -->|yes| REFUSED
    FREE -->|no| CLEARED
    WBIN -->|wall_open| WBO
    WBIN -->|wall_close| WBC
```

> **NC wiring:** If the input is in `nc_inputs`, it counts as pressed when the loop **opens**
> (button pressed, wire broken or loop already open at boot). The debounce (`delayed_on`) only acts when the raw
> input switches on, so the opening of an NC loop is detected at once. After the stop the status follows the limit
> switches again (section 13); the reason stays in the alarm (`E-STOP ACTIVE`) until the next request after the reset
> clears it.
>
> **First state after boot:** The inputs (`phys_input_N`) report their first state like every later change
> (`trigger_on_initial_state`), otherwise a roof that stands on its limit switch at boot would not be detected. For the
> E-STOP this is intended: an E-STOP that is pressed at boot locks the controller at once. A wall button held at boot,
> however, triggers nothing.
>
> **First value of the alarm:** `Alarm Status` has no value after boot until something sets it. `boot.yaml` sets it
> `debounce_limit_ms` + 1 s after the boot (the inputs have reported their first state by then), but only if it is
> still empty: `E-STOP ACTIVE` with `estop_locked`, the conflict text with `limit_conflict`, otherwise `CLEAR`. An
> E-STOP or conflict at boot has already set the alarm itself before; there is no `CLEAR` before it.
>
> **Unwired E-STOP:** a stand-in that never becomes active; the button `Reset E-STOP Lockout` does not exist then
> (nothing can lock the controller).

---

## 12. `stop_all_motors`

Called by: the cover stop action, the E-STOP handler (`estop_triggered`), the limit release check
(`release_check_h1` / `h2`), a limit switch conflict during a sequence (`limits_changed`) and
`Unsafe While Opening: stop` (`unsafe_armed`). The PRE-STEP of the sequences does not call it; it aborts the opposite
direction itself (`drive_abort_*`).

```mermaid
flowchart TD
    START(["stop_all_motors"])
    SCRIPTS["script.stop:\nsequence_move\nsequence_warning_siren\nrelease_check_h1 / h2\nmanual_power_off\nhooks drive_abort_open / drive_abort_close\n(start_motors_*, with impulse also impulse_*)"]
    RELAYS["switch.turn_off:\nmotor_open, motor_open_2\nmotor_close, motor_close_2\npower_h1, power_h2\nsiren"]
    FLAGS["roof_moving = false"]
    STATUS{"Current status?"}
    KEEP(["status unchanged\n(OPEN / CLOSED)"])
    SET_STOP(["status = STOPPED"])
    COVER["cover: current_operation = IDLE\npublish_state"]
    IMP["hook drive_stop\n(relay drive: nothing, impulse drive:\nimpulse_stop_h1 / h2 with new_dir = 0)"]

    START --> SCRIPTS --> RELAYS --> FLAGS --> STATUS
    STATUS -->|OPEN, CLOSED| KEEP
    STATUS -->|otherwise| SET_STOP
    KEEP --> COVER
    SET_STOP --> COVER
    COVER --> IMP
```

### Stop pulse for impulse drives (`impulse_stop_h1` / `h2`)

Applies only to `drive: impulse` (`drive_impulse.yaml`, hooks `drive_prepare` and `drive_stop`). An impulse drive runs on by itself after the start pulse, so switching the relays off does not stop it. Every
start pulse remembers the travel direction of the half (`impulse_dir_h1/h2`: 1 opens, -1 closes). The stop is
another pulse on the relay of the running direction (toggle drive: the same relay), with power relay and
delay as at the start, followed by 500 ms of rest.

| Call | `new_dir` | Effect |
|---|---|---|
| `stop_all_motors` (Stop, E-STOP) | 0 | pulse if the half is running |
| PRE-STEP of `sequence_move` when opening (`dir = 1`) | 1 | pulse only if the half is **closing** |
| PRE-STEP of `sequence_move` when closing (`dir = -1`) | -1 | pulse only if the half is **opening** |

**No** pulse is sent when the half already stands on its limit switch (the drive stops by itself, a pulse
would start a toggle drive again), when the half was not started (e.g. stagger delay) or
after a travel time timeout ("Limit Not Reached", drive state unknown). A sequence clears the remembered
directions in STEP 7. The PRE-STEP stops a drive that still runs in the opposite direction before the warning time:
so a toggle drive also reverses (stop pulse, then start pulse), and a pair drive does not keep running during the
warning time.

---

## 13. Cover Position Lambda (continuous evaluation)

Determines the position shown in Home Assistant.
Acts **only** when no movement is active.

```mermaid
flowchart TD
    START(["Cover lambda\ncontinuous"])
    MOVING{"status == Opening... /\nClosing... / Warning... /\nPre-Check...?"}
    SKIP(["return {} — no change\npublish_state of the sequence is the source of truth"])
    CONF{"limit_conflict?\n(open and close switch\nof one half on)"}
    LIM_C{"close limit H1\n(dual: AND H2) == true?"}
    POS0(["position = CLOSED = 0.0\nstatus = CLOSED (if different)"])
    LIM_O{"open limit H1\n(dual: AND H2) == true?"}
    POS1(["position = OPEN = 1.0\nstatus = OPEN (if different)"])
    NOLIM_C{"No close limits\nwired AND\nstatus == CLOSED?"}
    NOLIM_O{"No open limits\nwired AND\nstatus == OPEN?"}
    DRIFT{"Drift detection:\nstatus was OPEN/CLOSED\nbut no limit active\n(no warning while a motor relay of the opposite direction\nis on or in the 3 s after a movement that way: last_open_ms / last_close_ms,\nnor while the E-STOP lock or an ERROR alarm is set;\na limit switch that drops right after the arrival warns)"}
    WARN1(["alarm = WARNING: Roof drifted from OPEN limit!\nstatus = INTERMEDIATE\nposition = 0.5"])
    WARN2(["alarm = WARNING: Roof drifted from CLOSE limit!\nstatus = INTERMEDIATE\nposition = 0.5"])
    INT(["status = INTERMEDIATE\nposition = 0.5"])

    START --> MOVING
    MOVING -->|yes| SKIP
    MOVING -->|no| CONF
    CONF -->|yes| INT
    CONF -->|no| LIM_C
    LIM_C -->|yes| POS0
    LIM_C -->|no| LIM_O
    LIM_O -->|yes| POS1
    LIM_O -->|no| NOLIM_C
    NOLIM_C -->|yes| POS0
    NOLIM_C -->|no| NOLIM_O
    NOLIM_O -->|yes| POS1
    NOLIM_O -->|no| DRIFT
    DRIFT -->|status was OPEN| WARN1
    DRIFT -->|status was CLOSED| WARN2
    DRIFT -->|STOPPED or empty| INT
```

> **The status follows the limit switches.** If a limit is reached (in the two-half modes on both halves), the
> lambda sets the status to "OPEN" or "CLOSED", also after a restart (status empty before), after a stop
> or E-STOP at the limit, after an aborted sequence or when the roof was moved by hand. The
> override buttons (`Override: Mark Roof as OPEN/CLOSED`) therefore only exist without a limit switch for their direction
> (`slots/override_button.yaml`, included in `roro.yaml`). Without limit switches the
> state cannot be determined after a restart (status "INTERMEDIATE"); then `Unsafe While Open` decides
> (`close` closes, `close_if_fully_open` does not).
>
> **No settling time:** The limit switches follow the inputs at once, so after a stop the state is not
> stale. At boot the status can briefly be `INTERMEDIATE` until the inputs have reported their first state,
> and then follows the limit switches. A drift warning never replaces the E-STOP alarm while the lock is set, nor
> an `ERROR` alarm.
>
> **"STOPPED" is only a transient status:** If the roof does not stand on a limit switch after a stop, the
> lambda makes "INTERMEDIATE" of it at once; if it stands on one, the matching end status.

---

## 14. Reboot without Home Assistant

`core/reboot_without_ha.yaml` sets `api: reboot_timeout: 0s` (the ESPHome default reboots after 15 minutes without an
API client, also during a movement) and has its own check, every second (`network/wifi.yaml` switches off the same
timer of the WiFi component):

```mermaid
flowchart TD
    TICK(["every 1 s"])
    CONN{"Reboot Without Home Assistant = 0\nor an API client connected?"}
    MARK["ha_last_seen_ms = now"]
    TIME{"now - ha_last_seen_ms\n>= the set time?"}
    BUSY{"sequence_move, a motor relay\nor a power relay on?"}
    LOCK{"estop_locked, drive_fault\nor unsafe_override?"}
    WAIT(["nothing, check again in 1 s"])
    REBOOT(["App.safe_reboot()"])

    TICK --> CONN
    CONN -->|yes| MARK
    CONN -->|no| TIME
    TIME -->|no| WAIT
    TIME -->|yes| BUSY
    BUSY -->|yes| WAIT
    BUSY -->|no| LOCK
    LOCK -->|yes| WAIT
    LOCK -->|no| REBOOT
```

> A reboot that is due stays due: it follows within a second after the movement or the lock has ended, unless a client
> connects before. The time also starts at the boot, so without Home Assistant the controller reboots again each time it
> is over. A value that is set while nobody is connected (web interface) counts from that moment if it was 0 before.
> In the simulation one minute is one second (build flag `RORO_MINUTE_MS`).

---

## Configuration matrix: supported combinations

`roof_mode` and `drive` are set in `roro-config.yaml`; the relay pair (toggle or pair) follows from the wiring.

| `roof_mode` | `drive` | H1 relays | H2 relays | Impulse | Power relay |
|---|---|---|---|---|---|
| single | relay | open + close | — | — | optional |
| single | impulse | Toggle (open = close) or open + close | — | yes | optional |
| dual_sync | relay | open + close | open_2 + close_2 | — | optional (per half or shared) |
| dual_sync | impulse | Toggle or open + close | Toggle or open_2 + close_2 | yes | optional (per half or shared) |
| dual_stagger | relay | open + close | open_2 + close_2 | — | optional (per half or shared) |
| dual_stagger | impulse | Toggle or open + close | Toggle or open_2 + close_2 | yes | optional (per half or shared) |

Each half can also have a second drive (`relay_open_aux_hN` / `relay_close_aux_hN`), switched together with the
first one (section 1); with limit switches both limit logics have to be `and`.
