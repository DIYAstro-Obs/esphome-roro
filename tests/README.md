# Simulation tests

The roof logic is tested without hardware. `tests/sim/build_sim.py` generates a variant of the
controller for the ESPHome `host` platform: the core packages (`esphome-roro/core/*.yaml`) are used
unchanged, only the PCF8574 inputs and relays are replaced by template entities and a small roof
model. The tests start the compiled program and drive it through the native API, exactly like Home
Assistant does (`aioesphomeapi`).

## Running

The host platform only builds on Linux. On Windows use WSL (Ubuntu), the manually started GitHub workflow runs it on `ubuntu-latest`.

**Windows (by hand, never started by the deploy scripts):**

```powershell
.\scripts\check.ps1                 # firmware compile (ethernet + wifi) and simulation tests
.\scripts\check.ps1 -TestsOnly      # only the simulation tests (~3 min)
.\scripts\check.ps1 -FirmwareOnly   # only the firmware compile
.\scripts\check.ps1 -TestsOnly -k estop   # everything else goes to pytest
```

One-time setup: `wsl --install -d Ubuntu`, restart, create the Linux user, then once inside Ubuntu
`sudo apt install build-essential python3-venv python3-pip` (the compiler for the host platform).
No credentials are involved: the checks use dummy secrets and never need `sudo`. `check.ps1` mirrors
the repository to `~/.cache/roro-checks` inside WSL (builds on `/mnt/c` are slow), keeps the Python
environment in `~/.cache/roro-venv` and never copies `secrets.yaml` or `*.secrets`. The optional
`WSL_DISTRO` entry in `scripts/deployconf.secrets` selects the distribution.

**Linux / WSL directly:** `python3 tests/run_checks.py [--tests-only|--firmware-only] [pytest args]`,
or manually: `pip install -r tests/requirements.txt && python -m pytest`.

The simulation uses port 6053, run only one pytest process at a time.

## Layout

| File | Purpose |
|------|---------|
| `sim/build_sim.py` | Generates the simulation project (hardware layer + roof model) into `.sim-build/` |
| `roro.py` | Test client: process start/restart, entity access, waiting, relay interlock check |
| `profiles.py` | Installation profiles (roof mode, drive mode) applied through the `cfg_*` entities |
| `test_roof_motion.py` | Regular behaviour: open/close, stagger, stop, E-STOP, unsafe, auto-close, wall button |
| `test_impulse_modes.py` | Impulse drives (pulse length, power relay order, toggle vs. pair, jam, reversing, stop) |
| `test_regressions.py` | Regression tests for the bugs found in the review (status after aborts and reboots, NC inputs) |
| `ci/` | Dummy secrets and build variants for the firmware compile (CI and local) |
| `run_checks.py` | Local runner (started by `scripts/check.ps1`): firmware compile + tests in WSL |

Simulated wiring (relays 0/1 = H1 open/close, 2/3 = H2; inputs 0/1 = H1 limits open/close, 2/3 = H2,
4 = E-STOP, 5 = rain, 6 = mount parked, 7 = wall button open) is documented in `profiles.py`.
The roof model has three drive types, selected by the `Sim Drive` select: `relay` (moves while the relay is
on), `impulse_pair` (a pulse on the open/close relay starts the travel, a pulse for the running direction stops
it) and `impulse_toggle` (one relay per half: a pulse stops a running roof or starts it in the other direction).
`Sim Needs Power` makes the drive accept pulses only while the power relay (relay 4 = H1, 5 = H2) is on.
Inputs 4..7 are driven by the `Sim Input N` switches, `Sim Stuck` jams the roof, and
`RORO_SIM_POS=<0..1>` presets the roof position when the program is restarted (`RORO_SIM_POS_H2`
overrides the second half).

## Regression tests

`test_regressions.py` guards three bugs found in the review of 2026-10-05, all fixed:

* **BUG-1** An aborted sequence (unsafe condition, mount not parked) left the status on `Pre-Check...`.
* **BUG-2** After a reboot the status stayed `INTERMEDIATE` instead of following the limit switches,
  so the auto-close watchdog did not act on an open roof (default policy `ignore`).
* **BUG-3** The NC setting of an input was ignored for E-STOP and wall buttons.

For a newly found bug, write the test first and mark it `@pytest.mark.xfail(strict=True, reason="...")`:
the suite stays green, and once the bug is fixed the test fails with `XPASS(strict)` until the marker is removed.

## Not covered yet

Limit-switch logic variants (`aux`, `or`, `and`), aux limit switches, NC limit switches, operation without
limit switches, a jam of a single half, siren and warning delay, aux switches, unsafe arming delay and
cooldown, several unsafe inputs and the remaining unsafe actions have no scenarios yet (planned blocks 2 and 3).

## Findings

Behaviour that is unclear or possibly wrong is written as a test of the desired behaviour and marked
`xfail(strict=True)` with a reason starting with `FINDING:`; it waits for a decision and turns red when the
behaviour changes (then the marker goes). Currently there are none open. Resolved findings:

* An impulse drive that keeps running after its pulse was not stopped by `Stop` or the E-STOP; a toggle drive
  could not reverse an opening roof. Both are handled by the stop pulse (`impulse_stop_h1/h2`).
