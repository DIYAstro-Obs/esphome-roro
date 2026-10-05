"""Installation profiles the tests run against.

With the current runtime-configured firmware one simulation binary serves every profile: a
profile is applied through the cfg_* entities (the same ones Home Assistant uses). After the
planned move to a compile-time roro-config.yaml each profile becomes its own build.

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
    control_mode: str = "dual_relay"  # dual_relay | single_impulse | dual_impulse

    @property
    def halves(self) -> int:
        return 1 if self.roof_mode == "single" else 2

    @property
    def impulse(self) -> bool:
        return self.control_mode != "dual_relay"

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


async def apply_profile(
    r,
    profile: Profile,
    *,
    unsafe_action: str = "none",
    mark_closed: bool = True,
    estop: bool = True,
):
    """Configure the controller like a finished installation with the given profile."""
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

    await r.select("Roof Mode", profile.roof_mode)
    await r.select("Motor Control Mode", profile.control_mode)

    for half in range(1, profile.halves + 1):
        await r.select(f"Motor Open (Half {half})", f"phys_relay_{profile.open_relay(half)}")
        await r.select(f"Motor Close (Half {half})", f"phys_relay_{profile.close_relay(half)}")
        await r.select(f"Limit Open (Half {half})", f"phys_input_{2 * (half - 1)}")
        await r.select(f"Limit Close (Half {half})", f"phys_input_{2 * (half - 1) + 1}")
        if profile.impulse:
            await r.select(f"Power Relay (Half {half})", f"phys_relay_{profile.power_relay(half)}")

    if estop:
        await r.select("E-Stop Input", "phys_input_4")
    await r.select("Unsafe Input 1", "phys_input_5")
    await r.select("Mount Parked Input", "phys_input_6")
    await r.select("Wall Button Open Input", "phys_input_7")
    await r.select("Unsafe Condition Action", unsafe_action)

    await r.sim_input(6, True)  # mount parked (only matters when "Require Mount Parked" is on)

    if mark_closed:
        await r.press("Override: Mark Roof as CLOSED")
        await r.wait_status("CLOSED", timeout=3)
