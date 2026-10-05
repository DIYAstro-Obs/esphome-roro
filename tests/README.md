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
| `test_known_bugs.py` | Known bugs as tests of the desired behaviour (`xfail(strict=True)`) |
| `ci/` | Dummy secrets and build variants for the firmware compile (CI and local) |
| `run_checks.py` | Local runner (started by `scripts/check.ps1`): firmware compile + tests in WSL |

Simulated wiring (relays 0/1 = H1 open/close, 2/3 = H2; inputs 0/1 = H1 limits open/close, 2/3 = H2,
4 = E-STOP, 5 = rain, 6 = mount parked, 7 = wall button open) is documented in `profiles.py`.
Inputs 4..7 are driven by the `Sim Input N` switches, `Sim Stuck` jams the roof, and
`RORO_SIM_POS=<0..1>` presets the roof position when the program is restarted.

## Known bugs

`test_known_bugs.py` documents three bugs as tests of the desired behaviour. They are marked
`xfail(strict=True)`: the suite stays green today, and a fixed bug turns its test red until the marker
is removed, so the test stays as a regression guard.

* **BUG-1** An aborted sequence (unsafe condition, mount not parked) leaves the status on `Pre-Check...`.
* **BUG-2** After a reboot the status stays `INTERMEDIATE` instead of being derived from the limit switches,
  so the auto-close watchdog does not act on an open roof (default policy `ignore`).
* **BUG-3** The NC setting of an input is ignored for E-STOP and wall buttons.

## Not covered yet

Impulse drive modes (`single_impulse`, `dual_impulse`) need an impulse roof model in the simulation;
limit-switch logic variants (`aux`, `or`, `and`), aux limit switches, siren, aux switches and the
unknown-state policy `treat_as_open` have no scenarios yet.
