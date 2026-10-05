"""Installation profiles the tests run against.

With the current runtime-configured firmware one simulation binary serves every profile: a
profile is applied through the cfg_* entities (the same ones Home Assistant uses). After the
planned move to a compile-time roro-config.yaml each profile becomes its own build.

Wiring convention of the simulated hardware (see tests/sim/build_sim.py):
  relays 0/1 = H1 open/close, 2/3 = H2 open/close
  inputs 0/1 = H1 limit open/close, 2/3 = H2 limit open/close,
         4 = E-STOP, 5 = rain (unsafe 1), 6 = mount parked, 7 = wall button open
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    id: str
    roof_mode: str  # single | dual_sync | dual_stagger
    control_mode: str = "dual_relay"  # dual_relay | single_impulse | dual_impulse

    @property
    def halves(self) -> int:
        return 1 if self.roof_mode == "single" else 2


DUAL_RELAY_PROFILES = [
    Profile("single", "single"),
    Profile("dual_sync", "dual_sync"),
    Profile("dual_stagger", "dual_stagger"),
]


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
    await r.number("Power Relay Delay", 0)  # otherwise every half waits 1 s, also without a power relay
    for name in (
        "Travel Time Open (Half 1)",
        "Travel Time Close (Half 1)",
        "Travel Time Open (Half 2)",
        "Travel Time Close (Half 2)",
    ):
        await r.number(name, 5)  # the roof model needs 3 s for a full travel
    await r.number("Unsafe 1 Arm Delay", 0)
    await r.number("Unsafe 1 Cooldown", 0)

    await r.select("Roof Mode", profile.roof_mode)
    await r.select("Motor Control Mode", profile.control_mode)

    await r.select("Motor Open (Half 1)", "phys_relay_0")
    await r.select("Motor Close (Half 1)", "phys_relay_1")
    await r.select("Limit Open (Half 1)", "phys_input_0")
    await r.select("Limit Close (Half 1)", "phys_input_1")
    if profile.halves == 2:
        await r.select("Motor Open (Half 2)", "phys_relay_2")
        await r.select("Motor Close (Half 2)", "phys_relay_3")
        await r.select("Limit Open (Half 2)", "phys_input_2")
        await r.select("Limit Close (Half 2)", "phys_input_3")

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
