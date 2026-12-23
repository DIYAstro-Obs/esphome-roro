# Simulation tests

The roof logic is tested without hardware. `tests/sim/build_sim.py` generates a variant of the
controller for the ESPHome `host` platform: the core (`esphome-roro/roro.yaml` with `core/*.yaml` and the
slot files) is used unchanged, only the PCF8574 inputs and relays are replaced by 16 template inputs and 16
template relays and a small roof model. The tests start the compiled program and drive it through the native
API, exactly like Home Assistant does (`aioesphomeapi`).

Which relay and input is used for what, the roof mode, the drive and the limit logic are compile-time
settings (`esphome-roro/config/roro-config.yaml`), so every wiring a test needs is its own build. The wiring of
the simulated installations is in `wiring.py` (layouts: `full`, `sparse`, `nolimits`, ...), the list of builds in
`profiles.py` (`BUILDS`).

## Running

The host platform only builds on Linux. On Windows use WSL (Ubuntu), the manually started GitHub workflow runs it on `ubuntu-latest`.

**Windows (by hand, never started by the deploy scripts):**

```powershell
.\scripts\check.ps1                 # firmware compile (ethernet + wifi), the example configs and simulation tests
.\scripts\check.ps1 -TestsOnly      # only the simulation tests (the full run, about 40 min)
.\scripts\check.ps1 -Quick          # only the tests of the default and the first-throw installation (about 13 min)
.\scripts\check.ps1 -FirmwareOnly   # only the firmware compile (with the example configs)
.\scripts\check.ps1 -TestsOnly -k estop   # everything else goes to pytest
```

One-time setup: `wsl --install -d Ubuntu`, restart, create the Linux user, then once inside Ubuntu
`sudo apt install build-essential python3-venv python3-pip` (the compiler for the host platform).
No credentials are involved: the checks use dummy secrets and never need `sudo`. `check.ps1` mirrors
the repository to `~/.cache/roro-checks` inside WSL (builds on `/mnt/c` are slow), keeps the Python
environment in `~/.cache/roro-venv` and never copies `secrets.yaml` or `*.secrets`. The optional
`WSL_DISTRO` entry in `scripts/deployconf.secrets` selects the distribution.

**Quick run:** `-Quick` (`--quick`, environment variable `RORO_QUICK=1`) runs only what uses the default installation (`QUICK_BUILDS` in `profiles.py`: layout `full` and the first-throw layout `lite`); every other test is skipped before its build is compiled. It is meant for the daily loop; the full run stays what counts before a release.

**Linux / WSL directly:** `python3 tests/run_checks.py [--tests-only|--quick|--firmware-only] [pytest args]`,
or manually: `pip install -r tests/requirements.txt && python -m pytest`.

The simulation uses port 6053, run only one pytest process at a time. The first run compiles one build per configuration (30, at most `RORO_BUILD_JOBS` = 4 in parallel because each compile needs a gigabyte or two); later runs reuse the cached builds. A full run compiles all builds up front; a run with few tests (`-k ...`) compiles only the builds its tests ask for.

## Layout

| File | Purpose |
|------|---------|
| `sim/build_sim.py` | Generates one simulation project per configuration (roro-config.yaml + hardware layer + roof model) into `.sim-build/<roof_mode>-<control>-<limit_logic>-<layout>/` |
| `wiring.py` | The wiring of the simulated installations (layouts): which relay / input carries which function, as keys of roro-config.yaml |
| `roro.py` | Test client: process start/restart, entity access, waiting, relay interlock check |
| `profiles.py` | Installation profiles: roof mode, drive, limit logic and wiring select the compiled build (`Profile.build`, listed in `BUILDS`); only the operating values (timings, ...) are applied through the entities |
| `test_roof_motion.py` | Regular behaviour: open/close, stagger, stop, E-STOP, unsafe, auto-close, wall button, manual switches (interlock, power relay, stop at the limit), drift warning, pause when the roof reverses |
| `test_functions.py` | Warning delay and siren, aux switches, unsafe inputs (arming, cooldown, channels, before opening / while opening / while open, manual motor switches, override), mount parked, wall buttons |
| `test_limits.py` | Limit logic (primary/aux/or/and), dead primary switch, NC limit switches, no limit switches, a jammed half |
| `test_impulse_modes.py` | Impulse drives (pulse length, power relay order, toggle vs. pair, jam, reversing, stop) |
| `test_aux_drives.py` | Two drives per half (aux relays): both run together, Stop stops both, each has its own manual switch and interlock and stops at its own limit switch |
| `test_limit_monitoring.py` | Limit switch monitoring: a switch of the start position that does not release (and an automatic close that does not reach its limit: no retry), an open and a close switch at once, a change while the roof stands still (roof model: `Sim Close Limit Stuck H1`, `Sim Push H1`) |
| `test_movement_log.py` | The log lines of a movement: start, end and reason (limit, travel time, stop, E-STOP, reversal, automatic close, refused command) |
| `test_lite.py` | The first-throw installation (layout `lite`: one half, relay drive, primary limit switches, unsafe inputs 1 and 2); part of the quick run |
| `test_reboot_without_ha.py` | `Reboot Without Home Assistant`: off by default, reboots after the time without a client, waits for a movement, a manual motor switch, the E-STOP lock, a drive fault and the unsafe inputs override |
| `test_regressions.py` | Regression tests for the bugs found in the review and later (status after aborts and reboots, NC inputs, `Alarm Status` after a reboot) |
| `test_config_checks.py` | Wrong configurations fail with a message that names the problem; right ones produce exactly the wired entities (`esphome config` only, nothing is compiled) |
| `ci/` | Dummy secrets for the firmware compile (CI and local; the network variant is `esphome -s network wifi ...`) |
| `run_checks.py` | Local runner (started by `scripts/check.ps1`): firmware compile, example configs and tests in WSL |

Simulated wiring (channels; roro-config.yaml of a build gets channel + 1, as printed on a board)
(relays 0/1 = H1 open/close, 2/3 = H2, 4/5 = power relays, 6 = siren, 7/8 = aux switches, 9/10 and 11/12 = second
drive of H1 / H2;
inputs 0/1 = H1 limits open/close, 2/3 = H2, 4 = E-STOP, 5 = rain, 6 = mount parked, 7 = wall button open,
8/9/10 = unsafe 2/3/4, 11 = wall button close, 12..15 = aux limit switches) is documented in `wiring.py`.
The roof model has three drive types, fixed by the control of the build: `relay` (moves while the relay is
on), `impulse_pair` (a pulse on the open/close relay starts the travel, a pulse for the running direction stops
it) and `impulse_toggle` (one relay per half: a pulse stops a running roof or starts it in the other direction).
With power relays a drive only runs (relay) or accepts pulses (impulse) while the power relay of its half is on.
The inputs the model does not drive are driven by the `Sim Input N` switches (the state of the switch is the
level of the input; an input wired normally closed rests ON), `Sim Stuck` (or `Sim Stuck H1/H2` for one half)
jams the roof, and `RORO_SIM_POS=<0..1>` presets the roof position when the program is restarted
(`RORO_SIM_POS_H2` overrides the second half). `Sim Primary Dead` makes the primary limit switches never
report the limit. The aux limit switches (inputs 12..15, where the layout wires them) trigger at 60 % / 40 % of
the travel.

## Regression tests

`test_regressions.py` guards three bugs found in the review of 2026-10-05 and one found later, all fixed:

* **BUG-1** An aborted sequence (unsafe condition, mount not parked) left the status on `Pre-Check...`.
* **BUG-2** After a reboot the status stayed `INTERMEDIATE` instead of following the limit switches,
  so the auto-close watchdog did not act on an open roof (with what is today
  `Unsafe While Open: close_if_fully_open`).
* **BUG-3** The NC setting of an input was ignored for E-STOP and wall buttons.
* **BUG-4** After a reboot `Alarm Status` had no value until the first movement, so a rule on "Alarm Status is
  not CLEAR" reported an alarm. It now gets a value about 1 s after the boot (`core/boot.yaml`).

For a newly found bug, write the test first and mark it `@pytest.mark.xfail(strict=True, reason="...")`:
the suite stays green, and once the bug is fixed the test fails with `XPASS(strict)` until the marker is removed.

## Not covered yet

Not tested: the INA219 current sensor and the system monitor (`features/`), the network variants beyond
compiling them, the web interface and the OTA paths, and everything that needs real hardware (PCF8574 polarity,
wiring, relays).

## Findings

Behaviour that is unclear or possibly wrong is written as a test of the desired behaviour and marked
`xfail(strict=True)` with a reason starting with `FINDING:`; it waits for a decision and turns red when the
behaviour changes (then the marker goes). Currently none are open.

Documented behaviour that was decided to stay as it is:

* After a travel-time timeout an impulse drive gets no stop pulse (its state is unknown, a toggle drive would
  start again). An external E-STOP circuit has to cover this; the README says so.

Resolved:

* A stop or E-STOP during the stagger delay did not cancel `start_motors_*`, so the second roof half started
  after the stop (found while moving the drives into modules; `drive_abort_open/close` fix it, covered by
  `test_stop_during_the_stagger_delay_never_starts_the_second_half`).
* A limit logic that needs an aux switch (`and`, `aux`) without a mapped aux switch ended every movement with
  `Limit Not Reached`. An unmapped switch now does not take part (`roro_limit()`).
* `Require Mount Parked` also blocked the automatic close, so the roof stayed open in rain while the mount was
  not parked. The automatic close now ignores the check by default (alarm `Auto-Close: Unsafe! (mount NOT parked)`);
  `Require Mount Parked for Auto-Close` brings the old behaviour back.
* An impulse drive that keeps running after its pulse was not stopped by `Stop` or the E-STOP; a toggle drive
  could not reverse an opening roof. Both are handled by the stop pulse (`impulse_stop_h1/h2`).
* The watchdog interfered with a running sequence in its pre-check and warning phase (visible with what is
  today `Unsafe While Open: close`), left the status on `Closing...` when its close was refused
  and lost its own alarm `Auto-Close: Unsafe!`. The unsafe sensors started as "unknown" instead of "off".
* An unsafe input that armed while the roof opened did not stop it: the roof opened to the end and the watchdog
  closed it up to 5 s later (found on the A8 test rig). `Unsafe While Opening` (`stop`, `close`) now acts at once,
  also in the warning phase; the watchdog also closed a roof that a manual `Motor Open` switch moved, although the
  manual switches bypass the unsafe inputs.
