# HA-RoRo-Controller

ESPHome-based roll-off roof controller for astronomical observatories.
Runs on an ESP32 board (KinCony KC868-A8 or KC868-A16, ESP32 Relay X2) and integrates with Home Assistant.

> [!WARNING]
> **Under development.** This project is still under active development. Breaking changes are possible and even likely: the configuration file, the entities and the wiring options may change from one version to the next, and you may have to adapt your configuration and flash the firmware again.

## Features

- Single and dual-half roof support (sync, stagger)
- Drives: relay pair (H-bridge) or impulse (garage door style), one or two drives per half
- One configuration file for the wiring: which relay and input is used for what, compiled into the firmware
- Configurable limit switches per half (primary, aux, or/and logic), monitored while the roof moves and stands
- NC/NO input polarity per input
- Up to 4 unsafe inputs (rain, wind, power failure, ...) with arming delay and cooldown, one setting per situation (before opening, while opening, while open) and a timed override for a failed sensor
- E-STOP (latching, with reset button) and wall buttons
- Roof status follows the limit switches, also after a reboot
- ASCOM Alpaca for N.I.N.A. and others through Home Assistant (roof as Dome, see "ASCOM Alpaca")
- Manual motor override in Home Assistant with direction interlock
- Mount parked check before closing
- Warning siren with configurable delay
- 8 auxiliary relay outputs with configurable startup states
- System monitor (heap, uptime, reset reason)
- Encrypted OTA updates (upload in the web interface as a fallback)

## Project Structure

```
ha-roro-controller.yaml         # Entry point: ESP32, API, web interface, OTA, package list
esphome-roro/
  roro.yaml                     # The roof controller itself (board independent): includes everything below
  config/
    roro-config.yaml            # THE file to edit: device, board, network, roof mode, drive, limit logic, wiring
    examples/                   # Ready-made roro-config.yaml files for the KC868-A8, KC868-A16 and ESP32 Relay X2
    checks.yaml, checks/        # Wrong values in roro-config.yaml stop with a message that names the problem
  core/
    boot.yaml                   # Device name, compile-time constants (build flags), boot actions
    slots/                      # One file per wired relay / input (motor, limit switch, E-STOP, unsafe input, ...) and per operating value (cfg_*.yaml)
    logic_observatory.yaml      # Roof control sequences, unsafe handling, watchdog and cover entity
    reboot_without_ha.yaml      # Reboot when Home Assistant is not connected for a time (off by default)
    drive_relay.yaml            # Drive module: motor relays (drive: relay)
    drive_impulse.yaml          # Drive module: impulse / garage door drive (drive: impulse)
    roro_state.h, roro_config.h, roro_limits.h   # C++ helpers (roof state enum, constants, limit logic)
  network/
    ethernet_kincony_kc868_a8.yaml   # Ethernet of the KC868-A8 (default)
    ethernet_kincony_kc868_a16.yaml  # Ethernet of the KC868-A16
    wifi.yaml                        # WiFi (alternative)
  hardware/
    hw_kincony_kc868_a8.yaml        # KinCony KC868-A8 board configuration
    hw_kincony_kc868_a8_pins.yaml   # Physical I/O: phys_input_0..7, phys_relay_0..7 (all a board has to provide)
    hw_kincony_kc868_a16.yaml       # KinCony KC868-A16 board configuration
    hw_kincony_kc868_a16_pins.yaml  # Physical I/O: phys_input_0..15, phys_relay_0..15
    hw_esp32_relay_x2.yaml, hw_esp32_relay_x2_pins.yaml   # ESP32 Relay X2
  features/
    ina219_real.yaml            # INA219 current sensor (optional)
    system_monitor.yaml         # ESP32 diagnostics (heap, uptime, reset reason)
    system_monitor_wifi.yaml    # WiFi diagnostics (optional, WiFi boards only)
tests/                          # Simulation tests (see Tests)
scripts/                        # deploy.ps1, build.ps1, check.ps1 (WSL checks)
.github/workflows/ci.yml        # CI: firmware compile + simulation tests (started by hand)
```

Everything except the entry point lives in `esphome-roro/`. On Home Assistant all ESPHome devices share `/config/esphome/`, so the generic folder names (`core`, `hardware`, ...) are kept out of the top level to avoid clashes with other devices.

## Control Logic

The flowchart is the overview; [logic.md](logic.md) describes the logic in detail (sequences, watchdog, limit switch monitoring, unsafe inputs, manual switches).

```mermaid
flowchart TD
    %% ── Trigger Sources ──────────────────────────────────────
    HA([HA Cover Entity]) -->|open| SEQ_OPEN
    HA -->|close| SEQ_CLOSE
    HA -->|stop| STOP
    WALL_OPEN([Wall Button Open]) --> SEQ_OPEN
    WALL_CLOSE([Wall Button Close]) --> SEQ_CLOSE
    ESTOP([E-STOP Button]) --> STOP
    WATCHDOG -->|roof not CLOSED\nan input armed\nclose, or close_if_fully_open\nand roof OPEN| SEQ_CLOSE
    ARMED([Unsafe input arms]) --> ARMED_Q
    ARMED_Q -->|opening runs| WHILE_OPENING
    ARMED_Q -->|otherwise: at once| WATCHDOG

    %% ── Watchdog ─────────────────────────────────────────────
    subgraph WATCHDOG_BOX["Watchdog (every 5 s and when an input arms)"]
        WATCHDOG{{"Unsafe While Open\n= close / close_if_fully_open?\n(not while the override is on,\nnot while a manual motor switch is on)"}}
    end

    %% ── Unsafe While Opening ─────────────────────────────────
    subgraph WHILE_OPENING_BOX["Unsafe While Opening (not while the override is on)"]
        ARMED_Q{"Opening sequence\nrunning?"}
        WHILE_OPENING{"continue / stop / close\n(before the motors start,\nstop and close cancel the opening)"}
        WHILE_OPENING -->|stop| STOP
        WHILE_OPENING -->|close| SEQ_CLOSE
        WHILE_OPENING -->|continue| O6
    end

    %% ── Stop All Motors ──────────────────────────────────────
    STOP["stop_all_motors\n─────────────────\nStop all scripts\nAll motors off\nPower relays off\nSiren off\nroof_moving = false\nStatus → STOPPED"]

    %% ── OPEN Sequence ────────────────────────────────────────
    subgraph SEQ_OPEN["sequence_move (open)"]
        O1["STEP 1: Pre-Check\nStatus → Pre-Check..."]
        O1 --> O1A{"Unsafe Before Opening\n= prevent\nAND an input armed\nAND no override?"}
        O1A -->|yes| O_ERR1["Alarm → ERROR: Unsafe Condition!\nStatus → as before the pre-check"]:::error
        O1A -->|no| O2

        O2{"STEP 2: Safety Guard\nNo limit switch AND\nno travel time?"}
        O2 -->|yes| O_ERR2["Alarm → ERROR: No Limit + No Travel Time!\nStatus → as before the pre-check"]:::error
        O2 -->|no| O3

        O3["STEP 3: Warning Siren\nStatus → Warning...\n─────────────────\nEnable Warning Siren off → no sound\nrelay_siren none → no relay\nWarning Delay 0 → at once"]
        O3 --> O4

        O4["STEP 4: roof_moving = true"]
        O4 --> O5

        O5["STEP 5: Start the motors\nStatus → Opening...\n─────────────────\nrelay: motor relay on\nimpulse: power → delay → pulse\ndual_stagger: half 2 after the stagger delay\nsingle: half 1 only"]
        O5 --> O6

        O6["STEP 6: Wait for the end position\nTimeout = f(travel_time, stagger)"]
        O6 -->|end position reached\nor timeout| O7

        O7["STEP 7: All motors off\nPower relays off"]
        O7 --> O8

        O8{"STEP 8: Result\nLimit switch wired?"}
        O8 -->|no limit switch| O_OK["Status → OPEN ✓"]:::ok
        O8 -->|limit switch\nreached| O_OK
        O8 -->|limit switch\nnot reached| O_ERR3["Alarm → ERROR: Limit Not Reached!\nStatus → STOPPED"]:::error
    end

    %% ── CLOSE Sequence ───────────────────────────────────────
    subgraph SEQ_CLOSE["sequence_move (close)"]
        C1["STEP 1: Pre-Check\nStatus → Pre-Check..."]
        C1 --> C1A{"Require Mount Parked on\nAND mount NOT parked\nAND (manual close OR\nRequire Mount Parked\nfor Auto-Close on)?"}
        C1A -->|yes| C_ERR1["Alarm → ERROR: Mount Not Parked!\nStatus → as before the pre-check"]:::error
        C1A -->|no| C2

        C2{"STEP 2: Safety Guard\nNo limit switch AND\nno travel time?"}
        C2 -->|yes| C_ERR2["Alarm → ERROR: No Limit + No Travel Time!\nStatus → as before the pre-check"]:::error
        C2 -->|no| C3

        C3["STEP 3: Warning Siren\nStatus → Warning...\n(as for OPEN)"]
        C3 --> C4

        C4["STEP 4: roof_moving = true"]
        C4 --> C5

        C5["STEP 5: Start the motors\nStatus → Closing...\n(as for OPEN, close direction)"]
        C5 --> C6

        C6["STEP 6: Wait for the end position\nTimeout = f(travel_time, stagger)"]
        C6 -->|end position reached\nor timeout| C7

        C7["STEP 7: All motors off\nPower relays off"]
        C7 --> C8

        C8{"STEP 8: Result\nLimit switch wired?"}
        C8 -->|no limit switch| C_OK["Status → CLOSED ✓"]:::ok
        C8 -->|limit switch\nreached| C_OK
        C8 -->|limit switch\nnot reached| C_ERR3["Alarm → ERROR: Limit Not Reached!\nStatus → STOPPED"]:::error
    end

    %% ── Cover Status ─────────────────────────────────────────
    O_OK --> COVER_STATE
    C_OK --> COVER_STATE
    subgraph COVER_STATE["Cover Entity (HA)"]
        CS{"Limit switches\n(dual: both halves)"}
        CS -->|close active| COVER_CLOSED["COVER_CLOSED\nStatus → CLOSED"]
        CS -->|open active| COVER_OPEN["COVER_OPEN\nStatus → OPEN"]
        CS -->|none| COVER_UNK["Position 0.5\nStatus → INTERMEDIATE"]
    end

    %% ── Styles ───────────────────────────────────────────────
    classDef error fill:#c0392b,color:#fff,stroke:#922b21
    classDef ok fill:#27ae60,color:#fff,stroke:#1e8449
```

## Status, Alarm and E-STOP

The device reports the roof through the cover `Observatory Roof` and two text sensors, `Observatory Status` and `Alarm Status`. The status says **where the roof is**, the alarm says **why something did not happen**.

| Status | Meaning |
|--------|---------|
| `OPEN` / `CLOSED` | Roof is on the open / close limit switch (dual modes: both halves). Without limit switches the end of a successful travel sets it. |
| `INTERMEDIATE` | Roof is on no limit switch: stopped halfway, moved by hand, or unknown after a reboot without limit switches; also while an open and a close switch of one half are on at the same time. |
| `Pre-Check...`, `Warning...`, `Opening...`, `Closing...` | A sequence is running. |
| `STOPPED` | Transient after a stop, E-STOP or error; the controller turns it into `INTERMEDIATE` or, on a limit switch, into `OPEN` / `CLOSED`. |

- **With limit switches the status follows the hardware**, also after a reboot, after a stop at the end of the travel, after an aborted sequence or when the roof was moved by hand. The buttons `Override: Mark Roof as OPEN/CLOSED` therefore only exist without a limit switch for their direction (see "Operating without Limit Switches").
- **An aborted sequence gives the previous status back.** The reason is in `Alarm Status`: `ERROR: Unsafe Condition!`, `ERROR: Mount Not Parked!`, `ERROR: No Limit + No Travel Time!`, `E-STOP ACTIVE`; a limit that is not reached in time gives `ERROR: Limit Not Reached!`. `Auto-Close: Unsafe!` marks an automatic close (`Unsafe While Open`, or `Unsafe While Opening: close`; the watchdog of `Unsafe While Open` does not interfere with a running sequence, including its pre-check and warning phase, and a close it starts shows the normal sequence statuses), `WARNING: Roof drifted from ... limit!` a roof that left a limit switch while idle (not while a manual `Motor ...` switch moves it away and not in the 3 s after a motor relay of the other direction was on; a limit that is lost right after the roof arrived at it, e.g. because it springs back or the switch is loose, is reported). An automatic close that ends with `ERROR: Limit Not Reached!` is not tried again until a person starts a movement (as after a limit switch that did not release, see "Limit Switch Monitoring").
- **A request that starts clears the alarm** (`CLEAR`; an automatic close sets `Auto-Close: Unsafe!`). A request that the E-STOP lock or an open and a close switch at once refuse only sets its reason, without a `CLEAR` in between; the watchdog does not even try while they last.
- **After a boot the alarm is `CLEAR`**, about one second after the inputs report their first states. An E-STOP that is active at boot shows `E-STOP ACTIVE`, an open and a close switch that are on at once their conflict, both without a `CLEAR` before. An alarm from before the reboot is not kept.
- **The limit switch monitoring** (see "Limit Switch Monitoring") names the switch: `ERROR: Limit Close Not Released!` (with two halves or two drives e.g. `ERROR: Limit Close Aux (Half 1) Not Released!`), `ERROR: Limit Open and Close Active!` and, with a relay drive, `ERROR: Limit Close Changed While Idle!`. An error alarm is not replaced by the drift warning.
- **E-STOP** (`input_estop`): stops all motors, locks the roof and shows `E-STOP ACTIVE`. While locked, open and close requests are refused until `Reset E-STOP Lockout` is pressed. The reset only works once the E-STOP input is inactive again (button released, NC loop closed); otherwise it is refused and `Alarm Status` shows `E-STOP ACTIVE: release the E-STOP first`. The lock is not stored: after a reboot it is cleared, but an E-STOP input that is still active at boot triggers again. The input follows its polarity (`nc_inputs`, see "Input Polarity"), so a wire break in an NC loop triggers the E-STOP.

### Manual override

The switches `Motor Open` and `Motor Close` (for a dual roof `Motor Open (Half 1)`, `Motor Close (Half 1)` and `... (Half 2)`) are visible in Home Assistant as a manual emergency override, for example when the cover entity hangs. They drive the motor relays directly: **they bypass travel time, unsafe checks and the E-STOP lock, and the motor runs until you switch it off or its limit switch reports the end.** An unsafe input that arms meanwhile does not stop them; once they are off, `Unsafe While Open` decides. A switch switches itself off when the limit switch of its direction goes from free to reached while it runs. A limit switch that already reports the end when you switch on (e.g. a stuck one) does not stop it: then the motor runs until you switch it off, as without limit switches. The two directions of one drive are interlocked: switching one on first switches the opposite off and waits 300 ms for the relay to drop out. With a power relay (`relay_power_h1 / h2`, e.g. a main contactor) the switch first switches the power relay of its half on and the motor relay follows after `Power Relay Delay`, like a sequence; Stop or the E-STOP during that delay cancel the start. The power relay goes off the same delay after the last motor switch of the half (a power relay that both halves share: of both halves). A switch shows on once its motor relay is on. The switches are always off after a reboot.

A half with a second drive (aux relays, see "Wiring") has the switches `Motor Open Aux` and `Motor Close Aux` as well. Each switch moves only its own drive, for example to adjust one side of a half; the sequences, Stop and the E-STOP always switch both drives of a half together. A switch of the first drive stops at the primary limit switch, one of the second drive at the aux limit switch. Wire the limit switches of each drive into its own relay coils as well (end stop in hardware), because a manual switch started on a limit switch that already reports the end does not stop at it.

## Configuration

There are two kinds of settings:

* **`esphome-roro/config/roro-config.yaml`** holds what is fixed for an installation: device name, board, network, roof mode, drive, the limit switch logic and **the wiring** (which relay and input is used for what, which inputs are wired normally closed). They are compiled into the firmware, so changing one means flashing the device again (ESPHome dashboard: Install). A wrong value stops `esphome config` / Install with an error that names the problem (`CONFIG_ERROR_...`, see "Checks").
* **Home Assistant**, under the device's **Configuration** section: the operating values (travel times, delays, impulse duration, what the unsafe inputs do, siren on/off, ...). All values are stored in flash and survive power cycles.

### `roro-config.yaml`

The file is one flat list of keys; every key has to be present (the shipped file has all of them, with comments).

| Key | Values | Description |
|-----|--------|-------------|
| `name` | text | Device name (`<name>.local`, name in ESPHome and Home Assistant) |
| `log_level` | `DEBUG` `INFO` `WARN` | Log level: `INFO` logs every movement with its reason, `WARN` only problems |
| `hardware` | `kincony_kc868_a8` `kincony_kc868_a16` `esp32_relay_x2` | Board: `esphome-roro/hardware/hw_<hardware>.yaml` and `..._pins.yaml` (see "Hardware") |
| `network` | `ethernet` `wifi` | Network (see "Network"); `esp32_relay_x2` has no Ethernet |
| `ina219` | `true` `false` | INA219 current sensor on the I2C bus |
| `debounce_limit_ms` | time | Debounce of the inputs (default `50ms`) |
| `roof_mode` | `single` `dual_sync` `dual_stagger` | See below |
| `drive` | `relay` `impulse` | See below |
| `limit_logic_open`, `limit_logic_close` | `primary` `aux` `or` `and` | See "Limit Switch Logic" |
| `relay_*`, `input_*`, `nc_inputs` | number, `none`, list | The wiring, see "Wiring" |

**Examples** are in `esphome-roro/config/examples/`. For the KC868-A8: `kc868-a8_two-halves-relay.yaml` (two halves, H-bridge relays, shared power relay, siren, aux switches, NC E-STOP), `kc868-a8_single-impulse-toggle.yaml` (one half, garage-door style toggle drive with aux limit switches) and `kc868-a8_minimal.yaml`. For the KC868-A16: `kc868-a16_two-halves-four-drives.yaml` (two halves with two linear drives each, see "Hardware"). For the small ESP32 relay board there are `esp32-relay-x2_minimal.yaml` (one half, relay drive, two limit switches, two unsafe inputs, WiFi) and `esp32-relay-x2_impulse.yaml` (a garage-door style linear drive with one pulse relay per direction and limit switches that are HIGH at the stop). Copy one over `roro-config.yaml` and adjust it. `.\scripts\check.ps1` compiles every example.

---

### Roof Mode (`roof_mode`)

| Option | Description |
|--------|-------------|
| `single` | One roof half only. Only H1 motor and limits are used. |
| `dual_sync` | Two halves start simultaneously. |
| `dual_stagger` | Two halves start with a configurable delay between them. |

---

### Drive (`drive`)

| Option | Description |
|--------|-------------|
| `relay` | Standard H-bridge: two relays control direction (open/close). Motor runs until limit or travel time. |
| `impulse` | Garage door style: a short relay pulse starts the drive, it then runs by itself. With separate relays for open and close the drive is a pair drive, with the **same relay** for open and close a toggle drive. |

**Impulse drives.** What makes a drive a toggle drive is the wiring: use the same relay for `relay_open_hN` and `relay_close_hN` (for each half). A movement is started like this: power relay on (if wired), wait `Power Relay Delay`, relay pulse of `Impulse Duration`, power relay off. The drive is expected to run on by itself; the controller then waits for the limit switch or the travel time. With two halves the second pulse follows the first one (`dual_sync`) or after the stagger delay (`dual_stagger`).

**Stopping an impulse drive.** Switching a relay off does not stop a drive that runs on after its pulse, so `Stop` and the E-STOP send a **stop pulse** on the relay of the running direction (with power relay and delay as at the start). The same stop pulse is sent first when you request the opposite direction while the roof moves, so a toggle drive reverses with two pulses (stop, then start) and a pair drive does not keep running during the warning time. No pulse is sent when the half already stands on its limit switch, when it was not started yet (stagger delay) or after a travel-time timeout (`Limit Not Reached`): a toggle drive would start again on a pulse, and the real drive state is unknown after a timeout.

> [!WARNING]
> **Do not rely on the controller alone to stop an impulse drive.** The stop pulse needs the controller, the relay and the drive's own logic to work; after a travel-time timeout without limit switch, the drive may still be running. Cut the motor power with an E-STOP circuit outside the controller.

---

### Wiring

Every relay output and every input of the board gets its function in `roro-config.yaml`, **numbered as printed on the board**: KC868-A8 relays 1–8 and inputs D1–D8 = 1–8, KC868-A16 outputs Y01–Y16 = 1–16 and inputs X01–X16 = 1–16, ESP32 Relay X2 relays 1–2 and inputs 1–4. `none` means "not wired". **A function that is not wired does not exist**: it has no entity in Home Assistant and the logic ignores it (an unwired limit switch does not take part, an unwired mount input counts as parked, an unwired E-STOP never triggers). A relay or input can be used for one function only; the exceptions are a toggle drive (open and close on one relay) and one power relay shared by both halves.

| Key | Description |
|-----|-------------|
| `relay_open_h1`, `relay_close_h1` | Motor relays of half 1 (required). The same relay for both: toggle drive (`drive: impulse` only) |
| `relay_open_h2`, `relay_close_h2` | Motor relays of half 2 (required with `dual_sync` / `dual_stagger`, `none` with `single`) |
| `relay_open_aux_h1`, `relay_close_aux_h1`, `..._aux_h2` | Motor relays of a **second drive** of the half (e.g. one linear actuator per side): switched together with the first drive, own manual switches `Motor Open Aux` / `Motor Close Aux`. Both or none; with limit switches `limit_logic_open` and `limit_logic_close` have to be `and` (the half has reached its end when both drives have) |
| `relay_power_h1`, `relay_power_h2` | Power relay of the drive (switched on before, off after a movement) |
| `relay_siren` | Relay for the warning horn / siren |
| `relay_aux_1` … `relay_aux_8` | Auxiliary switches (lights, dew heaters, ...): entity `Auxiliary Switch N` |
| `input_limit_open_h1`, `input_limit_close_h1` | Primary limit switches of half 1 |
| `input_limit_open_aux_h1`, `input_limit_close_aux_h1` | Auxiliary limit switches of half 1 (combined with the primary switch by the limit logic) |
| `input_limit_*_h2`, `input_limit_*_aux_h2` | The same for half 2 |
| `input_estop` | E-STOP input — immediately stops all motion |
| `input_wall_open`, `input_wall_close` | Wall buttons to start the open / close sequence |
| `input_mount_parked` | Signal that the telescope mount is in its park position |
| `input_unsafe_1` … `input_unsafe_4` | Unsafe condition inputs (rain, wind, power failure, ...) |
| `nc_inputs` | List of inputs wired normally closed, e.g. `[5, 7]` (see below) |

### Input Polarity (`nc_inputs`)

An input is active when its signal is on (**NO**, normally open: the contact closes). List the input numbers of contacts wired **NC** (normally closed: the contact opens when the signal is active) in `nc_inputs`; the firmware inverts them. This applies to every function of that input: limit switches, unsafe inputs, mount parked, E-STOP and wall buttons. An NC E-STOP or wall button acts when its loop **opens** (button pressed or wire broken), not while the loop is closed. Only inputs that are wired for a function may be listed.

### Checks

A wrong `roro-config.yaml` stops `esphome config`, compile and Install with `Error including file '.../CONFIG_ERROR_<problem>.yaml'`; the file name says what is wrong, for example `a_relay_is_used_for_two_functions`, `an_input_number_does_not_exist_on_this_board`, `a_dual_roof_needs_relay_open_h2_and_relay_close_h2`, `a_dual_roof_needs_limit_switches_on_both_halves_or_on_none_for_each_direction`, `open_and_close_on_the_same_relay_needs_drive_impulse`, `aux_relays_need_limit_logic_and` or `nc_inputs_lists_an_input_that_is_not_wired` (`esphome-roro/config/checks.yaml` has them all).

---

### Limit Switch Logic

Applies separately for open and close direction.

| Option | Description |
|--------|-------------|
| `primary` | Only the primary limit switch counts (default) |
| `aux` | Only the auxiliary limit switch counts |
| `or` | Either primary or auxiliary triggers the limit |
| `and` | Both primary and auxiliary must trigger (redundancy) |

If no limit switch is configured: travel time expiry counts as success. The logic is set once for open and once for close and applies to both halves; in the dual modes both halves have to reach their limit, so for each direction either both halves have a limit switch or none (otherwise `esphome config` stops with a `CONFIG_ERROR`).

A switch that is not wired does not take part: with only the primary switch wired it decides whatever the logic says (so `aux`, `or` and `and` behave like `primary`), and with only the aux switch wired the aux switch decides. `or` also keeps working when one of two wired switches fails (the roof then stops at the other one).

### Limit Switch Monitoring

The controller watches the wired limit switches; the travel time stays the last fallback.

| Check | When | What happens |
|-------|------|--------------|
| **Release** | Every limit switch of the start position (opening: the close switches) that is on when the drive of a half starts has to release within `Limit Release Time` (default 3 s, `0` = off). With two drives per half the aux switch belongs to the second drive, so each drive is checked. | Everything stops (motors, power relays; an impulse drive that did not start gets no stop pulse), `ERROR: <switch> Not Released!`. The automatic close (unsafe condition) does **not** try again until a person starts a movement (cover, wall button) or the controller reboots, so a jammed drive is not driven again and again; a roof that stays open in the rain is the price for not twisting it. The same applies when an automatic close ends with `ERROR: Limit Not Reached!` (jammed on the way, broken close switch). |
| **Open and close at once** | An open and a close switch of one half are on at the same time: a broken switch or wire. | A running sequence stops, no movement starts while it lasts, status `INTERMEDIATE`, `ERROR: Limit Open and Close Active!`. |
| **Change while idle** (`drive: relay` only) | A limit switch changes while no sequence runs and no manual `Motor ...` switch is on (not in the first 5 s after boot and the 3 s after a movement): the roof is pushed or moves by itself. | Motors and power relays off, `ERROR: <switch> Changed While Idle!`. An impulse drive runs on by itself after its pulse and may have its own remote control, so it is not checked. |

Set `Limit Release Time` above the time your drive needs to leave its limit switch (measure it: the time from `Opening...` to the switch going off), with some margin. A switch that sits before the end of the travel (e.g. an aux switch used as a pre-limit) needs correspondingly more. The manual `Motor ...` switches are not monitored by these checks; they only stop at their own limit switch (see "Manual override").

> [!WARNING]
> **Operating without Limit Switches**
> It is technically possible to operate the roof without any limit switches (e.g. for garage door motors with internal mechanical limits). However, doing this is **highly discouraged for an autonomous observatory**.
> Without physical limit switches, the controller will be completely blind regarding the true position of the roof. Furthermore, after a power outage, the controller is unable to restore the "OPEN" state (the status becomes `INTERMEDIATE`). With `Unsafe While Open: close` the roof is still closed during rain or other unsafe conditions; with `close_if_fully_open` it would **not**. With limit switches the status is derived from them again after a reboot.

---

### Timing Settings

Defaults apply to a freshly flashed device; every value you change is stored and survives a reboot.

**A value only exists in Home Assistant when the installation needs it:** the travel times of half 1, the warning delay and the reboot without Home Assistant are always there; the values of half 2 need `roof_mode` `dual_sync` or `dual_stagger`, the stagger delay `dual_stagger`, the impulse durations `drive: impulse`, the power relay delay a wired `relay_power_h1 / h2`, the limit release time a wired limit switch, the siren switch `relay_siren`, the two mount parked switches `input_mount_parked`, the three `Unsafe ...` selects and the unsafe inputs override at least one `input_unsafe_N`, and `Reset E-STOP Lockout` `input_estop`. The logic uses a fixed internal value (the default below) for a value that is not shown. With one roof half the entities of the half have no suffix (`Travel Time Open`, `Motor Open`, `Limit Open`, `Impulse Duration`); with two halves they are `... (Half 1)` and `... (Half 2)`.

| Setting | Range | Default | Description |
|---------|-------|---------|-------------|
| `Travel Time Open` | 5–300 s | 60 s | Measured travel time for opening. Used as the timeout. |
| `Travel Time Close` | 5–300 s | 60 s | Measured travel time for closing. |
| `Travel Time Open (Half 2)`, `Travel Time Close (Half 2)` | 5–300 s | 60 s | The same for half 2 (half 1 then has `... (Half 1)`). |
| `Stagger Delay (2nd Half)` | 0–30 s | 3 s | Delay between the start of half 1 and half 2 in `dual_stagger` mode. |
| `Warning Delay` | 0–30 s | 5 s | Warning time before every movement (status `Warning...`). The siren sounds during it if `Enable Warning Siren` is on; the time runs also without siren. 0 = no delay. A request for the other direction while the motor relays run switches them off and waits 300 ms before anything else (relay drop-out, H-bridge), also with 0. |
| `Impulse Duration` | 100–2000 ms | 500 ms | Length of the relay pulse of an impulse drive (two halves: one value per half). |
| `Limit Release Time` | 0–30 s | 3 s | A limit switch of the start position has to release within this time after its drive started (see "Limit Switch Monitoring"); 0 = no check. Only with a limit switch wired. |
| `Power Relay Delay` | 0–10 s | 1 s | Delay after power relay ON (before motor start) and after motor OFF (before power relay OFF), also for the manual `Motor ...` switches. Only used for a half that has a power relay wired (`relay_power_h1 / h2`); without one the motor starts at once. |

Timeout for a movement = the travel time of half 1; with two halves `max(travel time half 1, stagger delay + travel time half 2)` (stagger delay 0 with `dual_sync`).

---

### Unsafe Inputs

Up to 4 unsafe condition inputs (e.g. rain, wind, power failure), wired with `input_unsafe_1 … 4`. The sensor `Unsafe Input N` shows the **armed** state. A wired input has:

| Setting | Description |
|---------|-------------|
| `Unsafe N Arm Delay` | Input must be active continuously for this many seconds before it is considered armed (0–300 s, default 10 s) |
| `Unsafe N Cooldown` | After the input goes inactive, it stays armed for this many seconds before clearing (0–3600 s, default 60 s) |

What an armed input does is set per situation, with three selects in Home Assistant (device, *Configuration*). Each reads like a sentence, e.g. "Unsafe While Opening: close":

| Setting | Options (default first) | Applies |
|---------|-------------------------|---------|
| `Unsafe Before Opening` | `allow`, `prevent` | to every open request (cover, wall button, the astronomy software through the cover). `prevent` refuses it while an input is armed: `ERROR: Unsafe Condition!`, the status goes back to what it was. |
| `Unsafe While Opening` | `continue`, `stop`, `close` | when an input **arms** while an opening runs (pre-check, warning, travel). `continue` opens to the end; `stop` stops the roof where it is (`ERROR: Unsafe Condition!`); `close` reverses it and closes (`Auto-Close: Unsafe!`). Before the motors run (pre-check, warning) `stop` and `close` cancel the opening and the roof stays where it was; `close` closes it if it was not closed. |
| `Unsafe While Open` | `nothing`, `close`, `close_if_fully_open` | when the roof stands and is not `CLOSED`. `close` closes it whatever its status (`OPEN`, `INTERMEDIATE`, `STOPPED`, an error, unknown after a boot); `close_if_fully_open` only a roof whose status is `OPEN` and leaves one that stands halfway or is unknown. |

- **While Opening applies during the movement, While Open once the roof stands.** `stop` + `close` stops the roof and then closes it; `stop` + `close_if_fully_open` leaves it half open; `continue` + `close` opens to the end and then closes.
- **Only the arming counts while opening.** An input that was armed already when the opening started does not turn the roof back: `Unsafe Before Opening: allow` let it open. `Unsafe While Open` decides once it stands.
- **At once, not every 5 s:** when an input arms, `Unsafe While Open` is checked right away. The watchdog checks it again every 5 s (after a boot, after a changed setting, after a refused close).
- **The manual motor switches bypass the unsafe inputs** (see "Manual override"): while one is on, nothing of this acts on the roof; once it is off, `Unsafe While Open` decides.
- **A closing roof** goes on closing, whatever an input does; the controller never opens the roof by itself.

**The defaults of a new controller are `allow`, `continue` and `nothing`:** an unsafe input is displayed, but the roof neither stays closed nor closes by itself until you set the three selects. For a rain sensor set `prevent`, `close` and `close`. The choices are stored in the controller and survive a restart.

The unsafe inputs protect the hardware, on every way to the roof (Home Assistant, automations, the astronomy software through the cover, the wall buttons) and without Home Assistant: wire the rain sensor to the controller. Whether the sky is good for observing (day, moon, clouds) is decided elsewhere, e.g. by [ASCOM Alpaca Safety](https://github.com/DIYAstro-Obs/ha-ascom-alpaca-safety) for the astronomy software; the controller does not read it.

#### Unsafe Inputs Override

For a failed sensor (e.g. a rain sensor that reports rain in the sun), switch on `Unsafe Inputs Override`. While it is on, an armed unsafe input neither blocks opening nor starts the automatic close; `Unsafe Input N` still shows the real state, and the E-STOP, the limit switch checks and the mount parked check still apply.

| Entity | Description |
|--------|-------------|
| `Unsafe Inputs Override` | Switches the override on. It switches itself off after the duration and is **off after every restart** of the controller, so a forgotten override cannot stay on. |
| `Unsafe Override Duration` | How long the override lasts from the moment it is switched on (1–1440 min, default 120). A changed value applies from the next switch-on; a running override keeps its end. |
| `Unsafe Override Remaining` | The minutes left (rounded up), 0 while the override is off. |

When the override ends while an input is armed and the roof is open, `Unsafe While Open` decides at the next watchdog check. `Alarm Status` is not changed by the override: a SafetyMonitor rule on "`Alarm Status` is not `CLEAR`" would otherwise report unsafe for the whole time. To ignore the inputs for good, set the three selects to `allow`, `continue` and `nothing`. The entities only exist with at least one wired unsafe input.

---

### Without Home Assistant

The roof logic runs on the controller. Without Home Assistant the wall buttons, the limit switches, the E-STOP and the unsafe inputs keep working.

| Setting | Range | Default | Description |
|---------|-------|---------|-------------|
| `Reboot Without Home Assistant` | 0–1440 min | 0 | The controller reboots when Home Assistant was not connected for this time; 0 = never. A way out for a network connection that hangs. |

ESPHome itself reboots a device after 15 minutes without a connection (Home Assistant or WiFi), whatever it is doing. These timers are switched off here, because they would stop a moving roof halfway. This setting only reboots while it does no harm and waits otherwise:

- **not while the roof is busy:** a movement (also its warning time), a manual motor switch or a power relay is on
- **not while a reboot would clear something that a person has to decide:** the E-STOP lock, the block of the automatic close after a drive fault, a running `Unsafe Inputs Override`

A reboot is still not free: the arming delays and cooldowns of the unsafe inputs start again, the auxiliary switches take their start states, and without limit switches the position of the roof is unknown afterwards. While Home Assistant stays away, the controller reboots again each time the time is over. Any API connection counts, also an open log in the ESPHome dashboard.

---

### Safety Switches

| Setting | Description |
|---------|-------------|
| `Enable Warning Siren` | Sound the siren during the warning time before each movement. Requires `relay_siren` to be wired. |
| `Require Mount Parked` | Block closing if the mount parked input is not active. Requires `input_mount_parked` to be wired (without it the mount counts as parked). |
| `Require Mount Parked for Auto-Close` | Also apply that check to the **automatic** close (rain, unsafe input). Default **off**: the automatic close then closes the roof even if the mount is not parked (weather protection comes first) and sets the alarm `Auto-Close: Unsafe! (mount NOT parked)`. With it on, the roof stays open in rain until the mount is parked (`ERROR: Mount Not Parked!`, the watchdog retries every 5 s). A manual close always needs the parked mount. |

---

### Auxiliary Switches

Up to 8 freely assignable relay outputs (`relay_aux_1 … 8` in `roro-config.yaml`), for example lights or dew heaters. They show up as `Auxiliary Switch N`; an aux switch without a relay does not exist. Stop and E-STOP leave them alone.

Each has a configurable startup state (`Aux Switch N - Start ON`): if enabled, the relay is turned on automatically after boot.

## Hardware

The board is chosen with `hardware:` in `esphome-roro/config/roro-config.yaml`. A board only provides its inputs and relays (`phys_input_N`, `phys_relay_N`) in `esphome-roro/hardware/`; the roof logic is the same for every board.

### KinCony KC868-A8 (`kincony_kc868_a8`)

- ESP32 with LAN8720 Ethernet
- 8x digital inputs D1–D8 via PCF8574 I2C expander (`1`–`8` in `roro-config.yaml`)
- 8x relay outputs via PCF8574 I2C expander (`1`–`8`)

### KinCony KC868-A16 (`kincony_kc868_a16`)

![Connection overview of the KC868-A16: terminals, headers, buttons and LEDs](docs/media/kc868-a16-connections.svg)

In the drawing, the digital inputs 1–16 are X01–X16 and the digital outputs 1–16 are Y01–Y16.

- ESP32 with LAN8720 Ethernet (the ESP32 version, not the A16v3 with ESP32-S3)
- 16x digital inputs X01–X16 via two PCF8574 (0x22, 0x21) (`1`–`16` in `roro-config.yaml`)
- 16x **MOSFET outputs** Y01–Y16 via two PCF8574 (0x24, 0x25) (`1`–`16`), at up to 0.5 A: enough for relay coils, not for motors. They are no relay contacts: an output that is on puts **plus** on its Y terminal, so the coil goes between Y and GND (flyback diodes are on the board). Y01–Y08 and Y09–Y16 each have **their own supply terminal** (e.g. +12 V), which the schematic does not connect to the power input of the board: without it no output of the block switches. The example `kc868-a16_two-halves-four-drives.yaml` drives four linear actuators with two automotive changeover relays each, the limit switches in the coil circuits, and a main contactor of the motor supply as power relay.
- Tested on a real board with one roof half (relay drive, two limit switches, two unsafe inputs, Ethernet): outputs Y01, Y02 and Y09–Y16, inputs X01–X04 and X09–X16. The example with four drives is compiled only.

### ESP32 Relay X2 (`esp32_relay_x2`), the small first setup

"ESP32_Relay_X2" of LC Technology and boards sold under that name: ESP32-WROOM-32E, two 10 A relays, **WiFi only** (`network: wifi`), no I2C bus. The board has no isolated inputs, so the four inputs are free header GPIOs (the header is labelled on the back of the board):

| In `roro-config.yaml` | GPIO | Used by the example |
|-----------------------|------|---------------------|
| relay `1` / `2` | 16 / 17 (active high) | motor open / close |
| input `1` / `2` | 32 / 33 | limit switch open / close |
| input `3` / `4` | 25 / 26 | unsafe input 1 / 2 |

An input is active when a contact pulls it to GND (internal pull-up). The example `esphome-roro/config/examples/esp32-relay-x2_minimal.yaml` wires one roof half with two limit switches and two unsafe inputs; everything else is `none` and does not exist.

Mind before wiring:
- The inputs are **not isolated** and the internal pull-up is weak: for a long cable add an external pull-up (1 to 10 kOhm to 3.3 V) or use an optocoupler.
- Wire the limit switches **additionally in series into the motor supply**, so that the motor stops even when the software does not.
- The board has no E-STOP input. Treat it as a bench setup until you have added an external emergency stop.
- A new controller does nothing on an unsafe input until you set `Unsafe Before Opening`, `Unsafe While Opening` and `Unsafe While Open` (see "Unsafe Inputs").

## Network

The controller uses Ethernet by default (KinCony KC868-A8, DHCP); the ESP32 Relay X2 has no Ethernet and needs `network: wifi`. To use WiFi instead, set `network: wifi` in `esphome-roro/config/roro-config.yaml` and add `wifi_ssid` and `wifi_password` to your `secrets.yaml`. The WiFi signal and IP diagnostics are included automatically. Ethernet and WiFi cannot be active at the same time (ESPHome rejects the configuration), the setting selects exactly one.

For a fixed IP address, either reserve one in your router or enable the commented `manual_ip` block in the network file and add `static_ip`, `gateway` and `subnet` to your `secrets.yaml`.

## Secrets

The API encryption key and the web interface login are not part of the repository. The configuration needs these three keys:

| Key | Purpose |
|-----|---------|
| `api_encryption_key` | Encrypts the connection to Home Assistant and the OTA firmware updates (32-byte base64 key; generate one with the command in `secrets.yaml.example` or with the [key generator on esphome.io](https://esphome.io/components/api/#configuration-variables), which creates the key in your browser) |
| `web_username` | User name for the built-in web interface |
| `web_password` | Password for the built-in web interface |

(`wifi_ssid` and `wifi_password` are only needed with `network: wifi`, `static_ip`, `gateway` and `subnet` only with `manual_ip`; see "Network".)

**Two places need these keys:**

1. **Locally:** copy `secrets.yaml.example` to `secrets.yaml` (ignored by git) and fill in your own values. The local file is used for `esphome config` / `esphome compile` on your PC.
2. **On Home Assistant (required before the first "Install"):** add the same three keys to `/config/esphome/secrets.yaml` (for example with the File editor or Studio Code Server add-on, keep the existing entries of your other devices):

   ```yaml
   api_encryption_key: "<32-byte base64 key>"
   web_username: "<user>"
   web_password: "<password>"
   ```

   The firmware is built on Home Assistant from the values in this file, so these are the ones that end up on the device. `deploy.ps1` does not upload `secrets.yaml`, so that the secrets of your other ESPHome devices are not overwritten.

If the ESPHome dashboard stops with `Secret '<name>' not defined`, that key is missing in `/config/esphome/secrets.yaml` on Home Assistant.

After flashing, Home Assistant asks for the encryption key once (Settings → Devices & Services → ESPHome). Until then the device is not reachable from Home Assistant. The roof logic (wall buttons, limit switches, auto-close watchdog) runs on the ESP32 and keeps working.

## OTA updates and ESPHome version

OTA updates are encrypted with the same `api_encryption_key` (`ota: encryption:`), so there is no separate OTA password. This needs **ESPHome 2026.9.0 or newer** (`min_version` in `ha-roro-controller.yaml`):

- **Home Assistant:** the ESPHome add-on must be 2026.9.0 or newer.
- **Your PC** (for `esphome config`, `scripts/build.ps1`): ESPHome 2026.9 needs a recent Python (3.13 or newer). `build.ps1` uses `py -3`; update with `py -3 -m pip install -U esphome`.
- **First update of an existing device:** a device that still runs firmware older than 2026.9.0 cannot accept encrypted OTA yet. If the upload fails, first install once with a temporary `password:` instead of `encryption:` (add it to the `ota:` block), then switch back to `encryption:` for the next update. A device without an OTA password should accept the first encrypted update directly.

**Web upload (emergency fallback):** the web interface also has a firmware upload form (`ota: platform: web_server`). It is meant as a last resort only. It is protected by `web_username` / `web_password` (HTTP digest auth: the password is not sent in cleartext, but the uploaded firmware is not encrypted), not by the encryption key, so use a strong, unique `web_password` and keep the device reachable only from your home network. Remove `- platform: web_server` from the `ota:` block in `ha-roro-controller.yaml` if you do not want this path.

## Deployment

`scripts/deploy.ps1` copies `ha-roro-controller.yaml` and the `esphome-roro/` folder to `/config/esphome/` on Home Assistant via SCP (the ESPHome dashboard then shows the device `ha-roro-controller`, click "Install"). Copy `scripts/deployconf` to `scripts/deployconf.secrets` (ignored by git) and set:

| Key | Purpose |
|-----|---------|
| `SSH_URL` | Host or `host:port` of the SSH add-on (required, port defaults to 22) |
| `SSH_USER` | SSH user (default `root`) |
| `SSH_PW` | Optional SSH password. Stored in plain text, so use it only for test systems. Leave empty to be asked on every deploy. |

`HA_URL` and `HA_TOKEN` may stay in the file (the template lists them as reserved for tools that talk to the HA API), but `deploy.ps1` does not use them.

Run `.\scripts\deploy.ps1 -DryRun` first: it prints the target (`user@host:port`) and the auth mode without connecting, so you can check that it points to the right system.

**Workflow:**
1. Once: add the three keys to `/config/esphome/secrets.yaml` on Home Assistant (see "Secrets").
2. `.\scripts\deploy.ps1` copies the project to Home Assistant.
3. In the ESPHome dashboard, click "Install" on `ha-roro-controller`.

## ASCOM Alpaca (N.I.N.A. and others)

Astronomy software talks ASCOM Alpaca. The controller itself does not speak Alpaca, Home Assistant does: install [ASCOM Alpaca Server](https://github.com/DIYAstro-Obs/ha-ascom-alpaca-server) (version 0.10.0 or newer) and map the entities of the controller. ASCOM has no "observatory" device type, a roll-off roof is a **Dome** with a shutter.

| Entity of the controller | Alpaca device | Set up in |
|--------------------------|---------------|-----------|
| `Observatory Roof` (cover) | Dome | ASCOM Alpaca Server, options: **Map Dome (roll-off roof)** |
| `Auxiliary Switch N` | Switch | ASCOM Alpaca Server, options: **Map Switch devices** |
| `Unsafe Input N`, `E-Stop`, `Alarm Status` | SafetyMonitor | [ASCOM Alpaca Safety](https://github.com/DIYAstro-Obs/ha-ascom-alpaca-safety): one rule per entity |

`ShutterStatus` of the Dome follows the cover: `opening` / `closing` while a movement runs (**from the moment the command is accepted, also during the warning time**, not only from the motor start), `Open` at position 100 %, `Closed` at 0 %, and `Error` when the roof stands halfway (status `INTERMEDIATE`), when the controller is not reachable or the state is unknown. `OpenShutter`, `CloseShutter` and `AbortSlew` call the cover services open, close and stop. There is no park and no slaving.

**A refused command is not an Alpaca error.** When the controller refuses to move (E-STOP lock, unsafe condition, mount not parked), the cover does not move and `ShutterStatus` stays as it is; the reason is in `Alarm Status`. The client then runs into its own timeout. For the decision "is it safe to observe" use the SafetyMonitor: rules such as `Unsafe Input 1` is `on` (arming delay and cooldown are already applied in the firmware, so the rule needs no delay of its own), `E-Stop` is `on` and `Alarm Status` is not `CLEAR` (an alarm stays until the next open or close request starts or the controller restarts).

## Tests

The roof logic is tested without hardware: a simulated roof runs the unchanged core logic on the ESPHome `host` platform, and the tests drive it through the native API (open/close for every roof mode, stagger, stop, E-STOP, unsafe inputs, auto-close, wall button, persisted configuration, status after reboot, NC inputs). The simulation needs Linux, so on Windows run `.\scripts\check.ps1` (WSL): it compiles the firmware for the Ethernet and WiFi variants and every example, and runs the tests. It is started by hand only, the deploy scripts never run it. The same checks can be started manually on GitHub (Actions tab, workflow "CI", "Run workflow"); they never run automatically. See [tests/README.md](tests/README.md).

## Web Interface

Available at `http://<name>.local` (`http://ha-roro-controller.local` with the shipped `roro-config.yaml`); it shows the entities and the logs and has the firmware upload (see "OTA updates and ESPHome version"). Log in with `web_username` / `web_password` from your `secrets.yaml` (digest authentication).

## License

GPL-3.0, see [LICENSE](LICENSE).
