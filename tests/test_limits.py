"""Limit switches and travel: logic of the primary and aux switches, NC wiring, operation without limit
switches and a jam of a single roof half.

In the simulation the aux limit switches trigger before the end of the travel (open at 60 %, close at 40 %,
see tests/sim/build_sim.py), so the position where the roof stops shows which switch ended the movement.
"""
import time

import pytest

from profiles import DUAL_SYNC, SINGLE as SINGLE_ROOF, Profile, apply_profile, replace

pytestmark = pytest.mark.slow

DRIVES = ["relay", "pair", "toggle"]

# the roof runs on a little after the aux limit switch
AUX_OPEN = (0.55, 0.85)
AUX_CLOSE = (0.15, 0.45)


def with_logic(profile: Profile, logic: str) -> Profile:
    """The same installation with another limit logic (compiled in, so another build)."""
    return replace(profile, id=f"{profile.id}-{logic}", limit_logic=logic)


def with_layout(profile: Profile, layout: str) -> Profile:
    """The same installation with another wiring (compiled in, so another build)."""
    return replace(profile, id=f"{profile.id}-{layout}", layout=layout)


# --- limit logic: primary / aux / or / and -------------------------------------------------
@pytest.mark.parametrize("profile", [SINGLE_ROOF, DUAL_SYNC], ids=lambda p: p.id)
@pytest.mark.parametrize(
    "logic, ends_on_aux",
    [("primary", False), ("aux", True), ("or", True), ("and", False)],
)
async def test_limit_logic_decides_where_the_roof_stops(roro, profile, logic, ends_on_aux):
    profile = with_logic(profile, logic)  # primary and aux limit switches are wired
    await apply_profile(roro, profile)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.5)
    for half in range(1, profile.halves + 1):
        if ends_on_aux:
            assert AUX_OPEN[0] <= roro.position(half) <= AUX_OPEN[1], roro.position(half)
        else:
            assert roro.position(half) == pytest.approx(1.0, abs=0.02)

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.5)
    for half in range(1, profile.halves + 1):
        if ends_on_aux:
            assert AUX_CLOSE[0] <= roro.position(half) <= AUX_CLOSE[1], roro.position(half)
        else:
            assert roro.position(half) == pytest.approx(0.0, abs=0.02)
    assert roro.all_relays_off()


async def test_or_logic_keeps_working_when_the_primary_switch_is_dead(roro):
    await apply_profile(roro, with_logic(SINGLE_ROOF, "or"))
    await roro.switch("Sim Primary Dead", True)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.5)
    assert AUX_OPEN[0] <= roro.position(1) <= AUX_OPEN[1]


async def test_a_dead_primary_switch_is_reported_with_primary_logic(roro):
    await apply_profile(roro, SINGLE_ROOF)  # logic "primary" (default), aux switches wired
    await roro.switch("Sim Primary Dead", True)

    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    await roro.settle(0.5)
    assert roro.all_relays_off()
    assert roro.status() == "INTERMEDIATE"  # the roof ran on, but no limit switch confirms a position


@pytest.mark.parametrize(
    "roof, logic", [("single", "aux"), ("single", "and"), ("dual_sync", "or")], ids=lambda v: v
)
async def test_an_unwired_aux_switch_does_not_take_part(roro, roof, logic):
    """With only the primary switches wired they decide, whatever the logic says (and/aux used to end
    every movement with 'Limit Not Reached')."""
    profile = Profile(f"{roof}-{logic}-sparse", roof, limit_logic=logic, layout="sparse")
    await apply_profile(roro, profile)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.3)
    for half in range(1, profile.halves + 1):
        assert roro.position(half) == pytest.approx(1.0, abs=0.02)

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.3)
    for half in range(1, profile.halves + 1):
        assert roro.position(half) == pytest.approx(0.0, abs=0.02)


async def test_an_unwired_primary_switch_leaves_the_aux_switch_in_charge(roro):
    await apply_profile(roro, with_layout(SINGLE_ROOF, "auxonly"))  # logic "primary" (default)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.5)
    assert AUX_OPEN[0] <= roro.position(1) <= AUX_OPEN[1]

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.5)
    assert AUX_CLOSE[0] <= roro.position(1) <= AUX_CLOSE[1]


# --- NC wiring of the limit switches -----------------------------------------------------------
@pytest.mark.parametrize("profile", [SINGLE_ROOF, DUAL_SYNC], ids=lambda p: p.id)
async def test_nc_limit_switches(roro, profile):
    await apply_profile(roro, with_layout(profile, "nclimits"))  # nc_inputs: [0, 1, ...]

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.3)
    for half in range(1, profile.halves + 1):
        assert roro.position(half) == pytest.approx(1.0, abs=0.02)

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.3)
    for half in range(1, profile.halves + 1):
        assert roro.position(half) == pytest.approx(0.0, abs=0.02)


async def test_nc_limit_switches_after_a_reboot(roro):
    await apply_profile(roro, with_layout(SINGLE_ROOF, "nclimits"))
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0)

    await roro.wait_status("OPEN", timeout=5)


# --- operation without limit switches ---------------------------------------------------------
@pytest.mark.parametrize("drive", DRIVES)
async def test_without_limit_switches_the_travel_time_ends_the_movement(roro, drive):
    profile = Profile(f"single-{drive}-nolimits", "single", drive, layout="nolimits")
    await apply_profile(roro, profile)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    assert time.monotonic() - t0 >= 4.5  # the travel time (5 s) has to run out
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(1.0, abs=0.02)
    assert roro.all_relays_off()

    t0 = time.monotonic()
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    assert time.monotonic() - t0 >= 4.5
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert roro.all_relays_off()


async def test_without_limit_switches_the_status_is_unknown_after_a_reboot(roro):
    await apply_profile(roro, with_layout(SINGLE_ROOF, "nolimits"))
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0)
    await roro.settle(1.5)
    assert roro.status() == "INTERMEDIATE"  # nothing reports the position

    await roro.press("Override: Mark Roof as OPEN")
    await roro.wait_status("OPEN", timeout=3)
    await roro.settle(1.0)
    assert roro.status() == "OPEN"  # without limit switches the override sticks


async def test_without_limit_switches_rain_after_a_reboot_closes_the_roof(roro):
    """Default policy treat_as_open: an unknown roof is closed when an unsafe input is armed."""
    await apply_profile(roro, with_layout(SINGLE_ROOF, "nolimits"), unsafe_action="auto_close")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0)
    await roro.sim_input(5, True)  # rain; the watchdog checks every 5 s, then the travel time runs

    await roro.wait_status("CLOSED", timeout=40)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)


# --- one roof half jams -----------------------------------------------------------------------
@pytest.mark.parametrize("jammed", [1, 2])
async def test_a_jammed_half_is_reported_and_the_roof_recovers(roro, jammed):
    """The jammed half does not leave its close switch: after the Limit Release Time both halves stop."""
    await apply_profile(roro, DUAL_SYNC)
    await roro.number("Limit Release Time", 1.5)
    other = 3 - jammed
    await roro.switch(f"Sim Stuck H{jammed}", True)

    roro.cover_open()
    await roro.wait_alarm(f"ERROR: Limit Close (Half {jammed}) Not Released!", timeout=10)
    await roro.settle(0.5)
    assert roro.all_relays_off()
    assert 0.2 < roro.position(other) < 0.9  # the free half was stopped as well
    assert roro.position(jammed) == pytest.approx(0.0, abs=0.02)
    assert roro.status() == "INTERMEDIATE"  # not both halves on a limit switch

    await roro.switch(f"Sim Stuck H{jammed}", False)  # the jam is cleared
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert roro.position(2) == pytest.approx(0.0, abs=0.02)


async def test_a_jammed_half_of_an_impulse_drive_is_reported(roro):
    """Half 2 does not leave its close switch: the running half 1 gets a stop pulse, half 2 none (it did not start,
    a pulse would start it)."""
    profile = Profile("dual_sync-pair", "dual_sync", "pair")
    await apply_profile(roro, profile)
    await roro.number("Limit Release Time", 1.5)
    await roro.switch("Sim Stuck H2", True)

    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Close (Half 2) Not Released!", timeout=10)
    t0 = time.monotonic()
    await roro.settle(2.0)
    assert 0.2 < roro.position(1) < 0.9  # stopped by its stop pulse
    assert roro.position(2) == pytest.approx(0.0, abs=0.02)
    assert roro.pulses(f"Hardware Relay {profile.open_relay(2)}", after=t0) == []
    assert roro.status() == "INTERMEDIATE"
    assert roro.all_relays_off()
