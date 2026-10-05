"""Limit switches and travel: logic of the primary and aux switches, NC wiring, operation without limit
switches and a jam of a single roof half.

In the simulation the aux limit switches trigger before the end of the travel (open at 60 %, close at 40 %,
see tests/sim/build_sim.py), so the position where the roof stops shows which switch ended the movement.
"""
import dataclasses
import time

import pytest

from profiles import Profile, apply_profile

pytestmark = pytest.mark.slow

SINGLE_ROOF = Profile("single", "single")
DUAL_SYNC = Profile("dual_sync", "dual_sync")
DRIVES = ["dual_relay", "dual_impulse", "single_impulse"]

# the polled limit switch lets the roof run on a little after the aux limit
AUX_OPEN = (0.55, 0.85)
AUX_CLOSE = (0.15, 0.45)


def all_relays_off(r) -> bool:
    return not any(r.relay(n) for n in range(8))


def with_logic(profile: Profile, logic: str) -> Profile:
    """The same installation with another limit logic (compiled in, so another build)."""
    return dataclasses.replace(profile, id=f"{profile.id}-{logic}", limit_logic=logic)


# --- limit logic: primary / aux / or / and -------------------------------------------------
@pytest.mark.parametrize("profile", [SINGLE_ROOF, DUAL_SYNC], ids=lambda p: p.id)
@pytest.mark.parametrize(
    "logic, ends_on_aux",
    [("primary", False), ("aux", True), ("or", True), ("and", False)],
)
async def test_limit_logic_decides_where_the_roof_stops(roro, profile, logic, ends_on_aux):
    profile = with_logic(profile, logic)
    await apply_profile(roro, profile, aux_limits=True)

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
    assert all_relays_off(roro)


async def test_or_logic_keeps_working_when_the_primary_switch_is_dead(roro):
    await apply_profile(roro, with_logic(SINGLE_ROOF, "or"), aux_limits=True)
    await roro.switch("Sim Primary Dead", True)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.5)
    assert AUX_OPEN[0] <= roro.position(1) <= AUX_OPEN[1]


async def test_a_dead_primary_switch_is_reported_with_primary_logic(roro):
    await apply_profile(roro, SINGLE_ROOF, aux_limits=True)  # logic "primary" (default)
    await roro.switch("Sim Primary Dead", True)

    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    await roro.settle(0.5)
    assert all_relays_off(roro)
    assert roro.status() == "INTERMEDIATE"  # the roof ran on, but no limit switch confirms a position


@pytest.mark.parametrize("profile", [SINGLE_ROOF, DUAL_SYNC], ids=lambda p: p.id)
@pytest.mark.parametrize("logic", ["aux", "or", "and"])
async def test_an_unmapped_aux_switch_does_not_take_part(roro, profile, logic):
    """With only the primary switches mapped they decide, whatever the logic says (and/aux used to end
    every movement with 'Limit Not Reached')."""
    profile = with_logic(profile, logic)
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


async def test_an_unmapped_primary_switch_leaves_the_aux_switch_in_charge(roro):
    await apply_profile(roro, SINGLE_ROOF, limits=False, aux_limits=True)  # logic "primary" (default)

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
    await apply_profile(roro, profile, nc_limits=True)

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
    await apply_profile(roro, SINGLE_ROOF, nc_limits=True)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0)
    await roro.switch("Sim Limits NC", True)  # the simulated wiring does not survive the restart

    await roro.wait_status("OPEN", timeout=5)


# --- operation without limit switches ---------------------------------------------------------
@pytest.mark.parametrize("drive", DRIVES)
async def test_without_limit_switches_the_travel_time_ends_the_movement(roro, drive):
    profile = Profile(f"single-{drive}", "single", drive)
    await apply_profile(roro, profile, limits=False)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    assert time.monotonic() - t0 >= 4.5  # the travel time (5 s) has to run out
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(1.0, abs=0.02)
    assert all_relays_off(roro)

    t0 = time.monotonic()
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    assert time.monotonic() - t0 >= 4.5
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert all_relays_off(roro)


async def test_without_limit_switches_the_status_is_unknown_after_a_reboot(roro):
    await apply_profile(roro, SINGLE_ROOF, limits=False)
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
    await apply_profile(roro, SINGLE_ROOF, limits=False, unsafe_action="auto_close")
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
    await apply_profile(roro, DUAL_SYNC)
    other = 3 - jammed
    await roro.switch(f"Sim Stuck H{jammed}", True)

    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    await roro.settle(0.5)
    assert all_relays_off(roro)
    assert roro.position(other) == pytest.approx(1.0, abs=0.02)  # the free half got to its end
    assert roro.position(jammed) == pytest.approx(0.0, abs=0.02)
    assert roro.status() == "INTERMEDIATE"  # not both halves on a limit switch

    await roro.switch(f"Sim Stuck H{jammed}", False)  # the jam is cleared
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert roro.position(2) == pytest.approx(0.0, abs=0.02)


async def test_a_jammed_half_of_an_impulse_drive_is_reported(roro):
    profile = Profile("dual_sync-dual_impulse", "dual_sync", "dual_impulse")
    await apply_profile(roro, profile)
    await roro.switch("Sim Stuck H2", True)

    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    await roro.settle(0.5)
    assert roro.position(1) == pytest.approx(1.0, abs=0.02)
    assert roro.position(2) == pytest.approx(0.0, abs=0.02)
    assert roro.status() == "INTERMEDIATE"
    assert all_relays_off(roro)
