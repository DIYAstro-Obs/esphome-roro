"""Wiring of the simulated installations: which relay / input of the simulated board is used for what.

Relays and inputs are compile-time settings (esphome-roro/config/roro-config.yaml), so every wiring is its own
simulation build. The numbers here are the simulated channels 0..15 (Hardware Relay N, Sim Input N);
roro-config.yaml numbers them as printed on a board, so build_sim.py writes channel + 1. A *layout* is a named wiring; `config_keys()` turns a build into the keys of roro-config.yaml.
The roof model (tests/sim/build_sim.py) drives the limit switch inputs, the tests drive the others with the
`Sim Input N` switches.

Relays:  0/1 = H1 open/close, 2/3 = H2 open/close (a toggle drive uses 0 for H1 and 2 for H2 for both),
         4/5 = power relay H1/H2, 6 = siren, 7/8 = auxiliary switch 1/2,
         9/10 = second drive (aux relays) of H1 open/close, 11/12 = of H2
Inputs:  0/1 = H1 limit open/close, 2/3 = H2, 4 = E-STOP, 5 = rain (unsafe 1), 6 = mount parked,
         7 = wall button open, 8/9/10 = unsafe 2/3/4, 11 = wall button close,
         12/13 = H1 aux limit open/close, 14/15 = H2 aux limit open/close

Layouts:
  full      everything wired (the default of the tests)
  sparse    motors and primary limit switches only
  nolimits  everything but the limit switches (the travel time ends the movement)
  auxonly   motors and aux limit switches only (primary switches not wired)
  nclimits  motors and primary limit switches, wired normally closed
  ncctl     motors, primary limit switches and all functions, E-STOP and wall button wired normally closed
  auxdrives two drives per half (aux relays), primary and aux limit switches (limit logic "and"), nothing else
  lite      the first-throw installation (two relays, four inputs): motors, primary limit switches and the
            unsafe inputs 1 and 2, nothing else (no E-STOP, siren, power relay, mount parked, wall buttons, aux)
"""

ROOF_MODES = ("single", "dual_sync", "dual_stagger")
# relay: one relay per direction (relay drive); pair: impulse drive with a relay per direction;
# toggle: impulse drive with one relay per half that toggles
CONTROLS = ("relay", "pair", "toggle")
LAYOUTS = ("full", "sparse", "nolimits", "auxonly", "nclimits", "ncctl", "lite", "auxdrives")

# inputs / relays of the functions
ESTOP_INPUT = 4
RAIN_INPUT = 5  # unsafe input 1
MOUNT_INPUT = 6
WALL_OPEN_INPUT = 7
WALL_CLOSE_INPUT = 11
UNSAFE_INPUT = {1: 5, 2: 8, 3: 9, 4: 10}
SIREN_RELAY = 6
AUX_RELAY = {1: 7, 2: 8}
# the second drive of a half: (open, close)
AUX_DRIVE_RELAYS = {1: (9, 10), 2: (11, 12)}

PRIMARY_LIMITS = {"full", "sparse", "nclimits", "ncctl", "lite", "auxdrives"}
AUX_LIMITS = {"full", "auxonly", "auxdrives"}
FUNCTIONS = {"full", "nolimits", "ncctl"}  # E-STOP, rain, mount, wall buttons, siren, aux, power relays
LITE_UNSAFE = (1, 2)  # the unsafe inputs the layout "lite" wires

# every key of roro-config.yaml that is a relay or an input
RELAY_KEYS = (
    ["relay_open_h1", "relay_close_h1", "relay_open_h2", "relay_close_h2",
     "relay_open_aux_h1", "relay_close_aux_h1", "relay_open_aux_h2", "relay_close_aux_h2",
     "relay_power_h1", "relay_power_h2", "relay_siren"]
    + [f"relay_aux_{n}" for n in range(1, 9)]
)
INPUT_KEYS = (
    [f"input_limit_{d}{a}_h{h}" for h in (1, 2) for d in ("open", "close") for a in ("", "_aux")]
    + ["input_estop", "input_wall_open", "input_wall_close", "input_mount_parked"]
    + [f"input_unsafe_{n}" for n in range(1, 5)]
)


def nc_inputs(roof_mode: str, layout: str) -> list:
    if layout == "nclimits":
        return [0, 1] if roof_mode == "single" else [0, 1, 2, 3]
    if layout == "ncctl":
        return [ESTOP_INPUT, WALL_OPEN_INPUT]
    return []


def config_keys(roof_mode: str, control: str, layout: str) -> dict:
    """The wiring keys of roro-config.yaml for one simulation build."""
    assert roof_mode in ROOF_MODES and control in CONTROLS and layout in LAYOUTS, (roof_mode, control, layout)
    dual = roof_mode != "single"
    toggle = control == "toggle"
    keys = {key: "none" for key in RELAY_KEYS + INPUT_KEYS}

    keys["relay_open_h1"] = 0
    keys["relay_close_h1"] = 0 if toggle else 1
    if dual:
        keys["relay_open_h2"] = 2
        keys["relay_close_h2"] = 2 if toggle else 3

    if layout == "auxdrives":
        keys["relay_open_aux_h1"], keys["relay_close_aux_h1"] = AUX_DRIVE_RELAYS[1]
        if dual:
            keys["relay_open_aux_h2"], keys["relay_close_aux_h2"] = AUX_DRIVE_RELAYS[2]

    if layout in PRIMARY_LIMITS:
        keys["input_limit_open_h1"], keys["input_limit_close_h1"] = 0, 1
        if dual:
            keys["input_limit_open_h2"], keys["input_limit_close_h2"] = 2, 3
    if layout in AUX_LIMITS:
        keys["input_limit_open_aux_h1"], keys["input_limit_close_aux_h1"] = 12, 13
        if dual:
            keys["input_limit_open_aux_h2"], keys["input_limit_close_aux_h2"] = 14, 15

    if layout in FUNCTIONS:
        keys["relay_power_h1"] = 4
        if dual:
            keys["relay_power_h2"] = 5
        keys["relay_siren"] = SIREN_RELAY
        for n, relay in AUX_RELAY.items():
            keys[f"relay_aux_{n}"] = relay
        keys["input_estop"] = ESTOP_INPUT
        keys["input_wall_open"] = WALL_OPEN_INPUT
        keys["input_wall_close"] = WALL_CLOSE_INPUT
        keys["input_mount_parked"] = MOUNT_INPUT
        for n, pin in UNSAFE_INPUT.items():
            keys[f"input_unsafe_{n}"] = pin
    if layout == "lite":
        for n in LITE_UNSAFE:
            keys[f"input_unsafe_{n}"] = UNSAFE_INPUT[n]
    return keys


def has_power(layout: str) -> bool:
    """The layout wires the power relays (a simulated drive then only runs or takes pulses while its one is on)."""
    return layout in FUNCTIONS
