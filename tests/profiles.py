"""Installation profiles the tests run against.

Roof mode, drive and limit logic are compile-time settings (esphome-roro/config/roro-config.yaml), so
every combination is its own simulation build (`Profile.build`); apply_profile starts the matching
program and then applies the rest of the installation through the entities Home Assistant uses.

Wiring convention of the simulated hardware (see tests/sim/build_sim.py):
  relays 0/1 = H1 open/close, 2/3 = H2 open/close, 4/5 = power relay H1/H2
         (a single_impulse drive uses relay 0 for H1 and relay 2 for H2 for both functions)
  inputs 0/1 = H1 limit open/close, 2/3 = H2 limit open/close,
         4 = E-STOP, 5 = rain (unsafe 1), 6 = mount parked, 7 = wall button open
"""
from dataclasses import dataclass

SIM_DRIVE = {"dual_relay": "relay", "dual_impulse": "impulse_pair", "single_impulse": "impulse_toggle"}


@dataclass(frozen=True)
class Profile:
    id: str
    roof_mode: str  # single | dual_sync | dual_stagger
    control_mode: str = "dual_relay"  # dual_relay | single_impulse (toggle) | dual_impulse (pair)
    limit_logic: str = "primary"  # primary | aux | or | and (open and close)

    @property
    def halves(self) -> int:
        return 1 if self.roof_mode == "single" else 2

    @property
    def impulse(self) -> bool:
        return self.control_mode != "dual_relay"

    @property
    def drive(self) -> str:
        """The compile-time drive of the firmware: relay | impulse (a toggle drive is a mapping)."""
        return "impulse" if self.impulse else "relay"

    @property
    def build(self) -> tuple:
        """Everything that is compiled in: (roof_mode, drive, limit_logic)."""
        return (self.roof_mode, self.drive, self.limit_logic)

    @property
    def toggle(self) -> bool:
        """single_impulse: open and close are the same relay (the drive toggles)."""
        return self.control_mode == "single_impulse"

    @property
    def sim_drive(self) -> str:
        return SIM_DRIVE[self.control_mode]

    def open_relay(self, half: int = 1) -> int:
        return 0 if half == 1 else 2

    def close_relay(self, half: int = 1) -> int:
        if self.toggle:
            return self.open_relay(half)
        return 1 if half == 1 else 3

    def power_relay(self, half: int = 1) -> int:
        return 4 if half == 1 else 5


DUAL_RELAY_PROFILES = [
    Profile("single", "single"),
    Profile("dual_sync", "dual_sync"),
    Profile("dual_stagger", "dual_stagger"),
]

IMPULSE_PROFILES = [
    Profile(f"{roof}-{drive}", roof, drive)
    for drive in ("dual_impulse", "single_impulse")
    for roof in ("single", "dual_sync", "dual_stagger")
]

ALL_PROFILES = DUAL_RELAY_PROFILES + IMPULSE_PROFILES

# limit logic variants (aux switches); the logic is compiled in
LOGIC_PROFILES = [
    Profile(f"{roof}-{logic}", roof, "dual_relay", logic)
    for roof in ("single", "dual_sync")
    for logic in ("aux", "or", "and")
]

# every build the tests need (compiled once, in parallel, at the start of a test session)
BUILDS = sorted({p.build for p in ALL_PROFILES + LOGIC_PROFILES})
DEFAULT_BUILD = ("single", "relay", "primary")


async def apply_profile(
    r,
    profile: Profile,
    *,
    unsafe_action: str = "none",
    mark_closed: bool = True,
    estop: bool = True,
    limits: bool = True,
    aux_limits: bool = False,
    nc_limits: bool = False,
):
    """Configure the controller like a finished installation with the given profile.

    limits=False       no limit switch is mapped (travel time ends the movement)
    aux_limits=True    aux limit switches on inputs 4..7 (the E-STOP, rain, mount parked and wall button
                       inputs are left unmapped, the roof model drives those inputs instead)
    nc_limits=True     the limit switches are wired normally closed (inputs 0..3, with aux 4..7)
    """
    await r.use(profile)  # the program with this roof mode, drive and limit logic compiled in

    # Test-friendly timing. The firmware defaults are production values (5 s warning, 60 s travel
    # time, 10 s unsafe arming delay, 60 s cooldown) and would make every scenario slow.
    await r.number("Warning Delay", 0)
    await r.number("Stagger Delay (2nd Half)", 0)
    await r.number("Power Relay Delay", 0)
    await r.number("Impulse Duration (Half 1)", 300)
    await r.number("Impulse Duration (Half 2)", 300)
    for name in (
        "Travel Time Open (Half 1)",
        "Travel Time Close (Half 1)",
        "Travel Time Open (Half 2)",
        "Travel Time Close (Half 2)",
    ):
        await r.number(name, 5)  # the roof model needs 3 s for a full travel
    await r.number("Unsafe 1 Arm Delay", 0)
    await r.number("Unsafe 1 Cooldown", 0)

    # the simulated drive type and, for impulse drives, a drive that needs its power relay
    await r.select("Sim Drive", profile.sim_drive)
    await r.switch("Sim Needs Power", profile.impulse)

    if nc_limits:
        await r.switch("Sim Limits NC", True)
        for n in range(8 if aux_limits else 4):
            await r.switch(f"Input {n} - Normally Closed", True)
    if aux_limits:
        await r.switch("Sim Aux Limits", True)

    for half in range(1, profile.halves + 1):
        await r.select(f"Motor Open (Half {half})", f"phys_relay_{profile.open_relay(half)}")
        await r.select(f"Motor Close (Half {half})", f"phys_relay_{profile.close_relay(half)}")
        if limits:
            await r.select(f"Limit Open (Half {half})", f"phys_input_{2 * (half - 1)}")
            await r.select(f"Limit Close (Half {half})", f"phys_input_{2 * (half - 1) + 1}")
        if aux_limits:
            await r.select(f"Limit Open Aux (Half {half})", f"phys_input_{4 + 2 * (half - 1)}")
            await r.select(f"Limit Close Aux (Half {half})", f"phys_input_{5 + 2 * (half - 1)}")
        if profile.impulse:
            await r.select(f"Power Relay (Half {half})", f"phys_relay_{profile.power_relay(half)}")

    if not aux_limits:  # inputs 4..7 carry the aux limit switches otherwise
        if estop:
            await r.select("E-Stop Input", "phys_input_4")
        await r.select("Unsafe Input 1", "phys_input_5")
        await r.select("Mount Parked Input", "phys_input_6")
        await r.select("Wall Button Open Input", "phys_input_7")
        await r.sim_input(6, True)  # mount parked (only matters when "Require Mount Parked" is on)
    await r.select("Unsafe Condition Action", unsafe_action)

    if mark_closed:
        await r.press("Override: Mark Roof as CLOSED")
        await r.wait_status("CLOSED", timeout=3)
