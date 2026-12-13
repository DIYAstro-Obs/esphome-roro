"""Installation profiles the tests run against.

Roof mode, drive, limit logic and the wiring (relays and inputs) are compile-time settings
(esphome-roro/config/roro-config.yaml), so every combination is its own simulation build (`Profile.build`).
apply_profile starts the matching program and then applies the operating values through the entities
Home Assistant uses. The wiring of the layouts is documented in wiring.py.

The builds the tests use are listed in BUILDS (compiled once, in parallel, at the start of a test session);
a Profile whose build is not listed is refused when it is created.
"""
import dataclasses
import os
from dataclasses import dataclass

import pytest

import wiring
from wiring import CONTROLS, ROOF_MODES

# quick run (scripts/check.ps1 -Quick): only the tests whose profile is one of QUICK_BUILDS run, the others are
# skipped before their build is compiled. The full run stays what counts before a release.
QUICK = os.environ.get("RORO_QUICK") == "1"


@dataclass(frozen=True)
class Profile:
    id: str
    roof_mode: str  # single | dual_sync | dual_stagger
    control_mode: str = "relay"  # relay | pair (impulse, relay per direction) | toggle (impulse, one relay)
    limit_logic: str = "primary"  # primary | aux | or | and (open and close)
    layout: str = "full"  # the wiring, see wiring.py

    def __post_init__(self):
        assert self.build in BUILDS, f"profile {self.id!r}: build {self.build} is not in profiles.BUILDS"

    @property
    def halves(self) -> int:
        return 1 if self.roof_mode == "single" else 2

    @property
    def impulse(self) -> bool:
        return self.control_mode != "relay"

    @property
    def build(self) -> tuple:
        """Everything that is compiled in: (roof_mode, control, limit_logic, layout)."""
        return (self.roof_mode, self.control_mode, self.limit_logic, self.layout)

    @property
    def toggle(self) -> bool:
        """Open and close are the same relay (the drive toggles)."""
        return self.control_mode == "toggle"

    @property
    def functions(self) -> bool:
        """E-STOP, rain, mount parked, wall buttons, siren, aux switches and power relays are wired."""
        return self.layout in wiring.FUNCTIONS

    def entity(self, base: str, half: int = 1) -> str:
        """The name of a per-half entity: a single roof has no suffix, two halves are "(Half 1)" / "(Half 2)"."""
        return base if self.roof_mode == "single" else f"{base} (Half {half})"

    def open_relay(self, half: int = 1) -> int:
        return 0 if half == 1 else 2

    def close_relay(self, half: int = 1) -> int:
        if self.toggle:
            return self.open_relay(half)
        return 1 if half == 1 else 3

    def power_relay(self, half: int = 1) -> int:
        return 4 if half == 1 else 5

    def aux_open_relay(self, half: int = 1) -> int:
        """The open relay of the second drive of a half (layout "auxdrives")."""
        return wiring.AUX_DRIVE_RELAYS[half][0]

    def aux_close_relay(self, half: int = 1) -> int:
        return wiring.AUX_DRIVE_RELAYS[half][1]


def replace(profile: Profile, **changes) -> Profile:
    """The same installation with other settings (a profile only exists for a listed build)."""
    return dataclasses.replace(profile, **changes)


# every build the tests use. A limit logic other than "primary" is only used with the relay drive.
_LOGIC_ROOFS = ("single", "dual_sync")
BUILDS = sorted(
    set(
        # all roof modes x drives, fully wired
        [(roof, control, "primary", "full") for roof in ROOF_MODES for control in CONTROLS]
        # limit logics with aux limit switches wired
        + [(roof, "relay", logic, "full") for roof in _LOGIC_ROOFS for logic in ("aux", "or", "and")]
        # only motors and primary limit switches (no siren / power relay / E-STOP / ...)
        + [(roof, "relay", "primary", "sparse") for roof in _LOGIC_ROOFS]
        # an aux limit switch that is not wired does not take part, whatever the logic says
        + [("single", "relay", "aux", "sparse"), ("single", "relay", "and", "sparse"), ("dual_sync", "relay", "or", "sparse")]
        # no limit switches: the travel time ends the movement
        + [("single", control, "primary", "nolimits") for control in CONTROLS]
        # only aux limit switches wired
        + [("single", "relay", "primary", "auxonly")]
        # limit switches wired normally closed
        + [(roof, "relay", "primary", "nclimits") for roof in _LOGIC_ROOFS]
        # E-STOP and wall button wired normally closed
        + [("single", "relay", "primary", "ncctl")]
        # the first-throw installation: motors, primary limit switches, unsafe inputs 1 and 2
        + [("single", "relay", "primary", "lite")]
        # two drives per half (aux relays) with the limit switches of both drives
        + [(roof, "relay", "and", "auxdrives") for roof in _LOGIC_ROOFS]
    )
)
DEFAULT_BUILD = ("single", "relay", "primary", "full")
# what the quick run builds and runs: the default installation and the first-throw installation
QUICK_BUILDS = [DEFAULT_BUILD, ("single", "relay", "primary", "lite")]

# --- the profiles of the tests -------------------------------------------------------------------
SINGLE = Profile("single", "single")
DUAL_SYNC = Profile("dual_sync", "dual_sync")
STAGGER = Profile("dual_stagger", "dual_stagger")

# the same single roof with another wiring
SPARSE = replace(SINGLE, id="single-sparse", layout="sparse")  # motors and primary limit switches only
NOLIMITS = replace(SINGLE, id="single-nolimits", layout="nolimits")  # no limit switches
NCCTL = replace(SINGLE, id="single-ncctl", layout="ncctl")  # E-STOP and wall button wired normally closed
LITE = replace(SINGLE, id="single-lite", layout="lite")  # the first throw: motors, limits, unsafe inputs 1 and 2

ALL_PROFILES = [
    Profile(f"{roof}-{control}" if control != "relay" else roof, roof, control)
    for control in CONTROLS
    for roof in ROOF_MODES
]


def skip_in_quick_run(profile: Profile) -> None:
    """In the quick run (scripts/check.ps1 -Quick) a test whose profile is not one of QUICK_BUILDS is skipped before
    its build is compiled."""
    if QUICK and profile.build not in QUICK_BUILDS:
        pytest.skip("not part of the quick run (scripts/check.ps1 -Quick)")


async def apply_profile(
    r,
    profile: Profile,
    *,
    before_opening: str = "allow",
    while_opening: str = "continue",
    while_open: str = "nothing",
    mark_closed: bool = True,
):
    """Configure the controller like a finished installation with the given profile.

    The wiring is part of the profile (compiled in); this sets the operating values for fast tests.
    """
    skip_in_quick_run(profile)
    await r.use(profile)  # the program with this roof mode, drive, limit logic and wiring compiled in

    # Test-friendly timing. The firmware defaults are production values (5 s warning, 60 s travel
    # time, 10 s unsafe arming delay, 60 s cooldown) and would make every scenario slow.
    # An installation only has the operating values its wiring needs (no Stagger Delay without the stagger mode, ...).
    # (a number is only set when the build has it; a wrong name must not silently leave the production timing in place)
    assert r.has("number", profile.entity("Travel Time Open")), f"profile {profile.id!r}: no travel time entity"
    values = {"Warning Delay": 0, "Stagger Delay (2nd Half)": 0, "Power Relay Delay": 0}
    for half in range(1, profile.halves + 1):
        values[profile.entity("Impulse Duration", half)] = 300
        # the roof model needs 3 s for a full travel
        values[profile.entity("Travel Time Open", half)] = 5
        values[profile.entity("Travel Time Close", half)] = 5
    for name, value in values.items():
        if r.has("number", name):
            await r.number(name, value)

    if profile.functions:
        await r.number("Unsafe 1 Arm Delay", 0)
        await r.number("Unsafe 1 Cooldown", 0)
        await r.sim_input(wiring.MOUNT_INPUT, True)  # mount parked (only matters when "Require Mount Parked" is on)
    elif profile.layout == "lite":
        for n in wiring.LITE_UNSAFE:
            await r.number(f"Unsafe {n} Arm Delay", 0)
            await r.number(f"Unsafe {n} Cooldown", 0)
    # what an armed unsafe input does (the firmware defaults: allow / continue / nothing)
    unsafe = {
        "Unsafe Before Opening": before_opening,
        "Unsafe While Opening": while_opening,
        "Unsafe While Open": while_open,
    }
    if r.has("select", "Unsafe Before Opening"):  # only with an unsafe input wired
        for name, option in unsafe.items():
            await r.select(name, option)
    else:
        assert (before_opening, while_opening, while_open) == ("allow", "continue", "nothing"), (
            f"profile {profile.id!r} wires no unsafe input: {unsafe} cannot be set"
        )

    if mark_closed:
        # the roof model starts closed; without close limit switches nothing reports it, so it is marked closed
        # (the override button only exists without a close limit switch)
        if r.has("button", "Override: Mark Roof as CLOSED"):
            await r.press("Override: Mark Roof as CLOSED")
        await r.wait_status("CLOSED", timeout=3)
