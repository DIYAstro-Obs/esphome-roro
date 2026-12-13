"""Limit switch monitoring.

1. Release check: every limit switch of the start position has to release within the Limit Release Time after the
   drive of its half started; otherwise everything stops and the alarm names the switch. The automatic close does
   not try again until a person starts a movement (nor after an automatic close that did not reach its limit).
2. An open and a close switch of one half cannot be on at the same time (a broken switch or wire): a running
   sequence stops, no movement starts while it lasts.
3. With a relay drive no limit switch may change while the roof stands still (pushed by hand, moving by itself).

Roof model helpers (tests/sim/build_sim.py): "Sim Stuck" keeps the roof where it is, "Sim Close Limit Stuck H1" makes
the primary close switch of half 1 report the limit all the time (a shorted wire), "Sim Push H1" pushes half 1 open
by hand. The aux switches of the model come on at 60 % (open) and 40 % (close) of the travel (3 s).
"""
import time

import pytest

import wiring
from profiles import DUAL_SYNC, SINGLE, Profile, apply_profile

pytestmark = pytest.mark.slow

PAIR = Profile("single-pair", "single", "pair")
CONFLICT = "ERROR: Limit Open and Close Active!"


# --- 1. release check ----------------------------------------------------------------------------
async def test_a_switch_that_stays_on_while_the_roof_moves_stops_it(roro):
    """The roof moves, but the close switch of half 1 stays on: the alarm names the switch and both halves stop."""
    await apply_profile(roro, DUAL_SYNC)
    await roro.number("Limit Release Time", 1.5)
    await roro.switch("Sim Close Limit Stuck H1", True)

    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Close (Half 1) Not Released!", timeout=10)
    await roro.settle(0.5)
    assert roro.all_relays_off()
    assert 0.2 < roro.position(1) < 0.9
    assert 0.2 < roro.position(2) < 0.9
    assert roro.status() == "INTERMEDIATE"


async def test_a_release_time_of_0_switches_the_check_off(roro):
    await apply_profile(roro, SINGLE)
    await roro.number("Limit Release Time", 0)
    await roro.switch("Sim Stuck", True)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)  # only the travel time (5 s) ends it
    assert not roro.ever("text_sensor", "Alarm Status", "ERROR: Limit Close Not Released!", after=t0)


async def test_no_automatic_close_after_a_release_fault_until_a_person_starts_one(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=10)
    await roro.switch("Sim Stuck", True)
    await roro.sim_input(wiring.RAIN_INPUT, True)  # rain: the watchdog closes the roof (it checks every 5 s)

    await roro.wait_alarm("ERROR: Limit Open Not Released!", timeout=15)
    t0 = time.monotonic()
    await roro.settle(12)  # two more rounds of the watchdog
    assert roro.pulses(f"Hardware Relay {SINGLE.close_relay()}", after=t0) == []
    assert roro.alarm() == "ERROR: Limit Open Not Released!"

    await roro.switch("Sim Stuck", False)  # the jam is cleared, a person closes the roof
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=15)


async def test_no_automatic_close_after_one_that_did_not_reach_its_limit(roro):
    """An automatic close that ends with "Limit Not Reached" (jammed on the way, broken switch) is not started again
    every 5 s; a person can still close the roof."""
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=10)
    await roro.sim_input(wiring.RAIN_INPUT, True)  # rain: the watchdog closes the roof (it checks every 5 s)

    close_relay = f"Hardware Relay {SINGLE.close_relay()}"
    await roro.wait_for("switch", close_relay, lambda v: v is True, 10, "automatic close started")
    await roro.settle(1.5)  # past the open aux switch (60 %): the start position is left, the release check is done
    await roro.switch("Sim Stuck", True)  # the roof jams halfway

    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=10)
    t0 = time.monotonic()
    await roro.settle(12)  # two more rounds of the watchdog
    assert roro.pulses(close_relay, after=t0) == []
    assert roro.alarm() == "ERROR: Limit Not Reached!"

    await roro.switch("Sim Stuck", False)  # the jam is cleared, a person closes the roof
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=15)


# --- 2. open and close switch at the same time -----------------------------------------------------
async def test_open_and_close_switch_at_once_block_every_movement(roro):
    await apply_profile(roro, SINGLE)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=10)

    await roro.switch("Sim Close Limit Stuck H1", True)  # the close switch reports the limit at the open roof
    await roro.wait_alarm(CONFLICT, timeout=3)
    await roro.wait_status("INTERMEDIATE", timeout=3)  # the position is unknown

    t0 = time.monotonic()
    roro.cover_close()
    await roro.settle(2.0)
    assert roro.first_on(f"Hardware Relay {SINGLE.close_relay()}", after=t0) is None
    assert roro.alarm() == CONFLICT

    await roro.switch("Sim Close Limit Stuck H1", False)  # repaired
    await roro.wait_for("binary_sensor", "Limit Close", lambda v: v is False, 3, "close switch off")
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=15)


async def test_open_and_close_switch_at_once_at_boot_are_the_alarm_and_block_every_movement(roro):
    await apply_profile(roro, SINGLE)

    await roro.restart(RORO_SIM_POS=1.0, RORO_SIM_CLOSE_STUCK_H1=1)  # open roof, the close switch is stuck

    await roro.wait_alarm(CONFLICT, timeout=5)
    roro.cover_close()
    await roro.settle(2.0)
    assert roro.all_relays_off()
    assert roro.alarm() == CONFLICT
    # the first value of the alarm after the boot does not cover the conflict, not even for a moment
    assert not roro.ever("text_sensor", "Alarm Status", "CLEAR", after=roro.started_at)


async def test_open_and_close_switch_at_once_stop_a_moving_roof(roro):
    await apply_profile(roro, SINGLE)
    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
    await roro.settle(1.5)  # both close switches have released (the aux switch at 40 %)

    await roro.switch("Sim Close Limit Stuck H1", True)  # no conflict yet: no open switch is on
    await roro.wait_alarm(CONFLICT, timeout=5)  # the open aux switch comes on at 60 %
    await roro.settle(0.5)
    assert roro.all_relays_off()
    assert roro.position(1) < 0.9
    assert roro.status() == "INTERMEDIATE"


# --- 3. a change while the roof stands still --------------------------------------------------------
async def test_a_roof_pushed_by_hand_is_reported(roro):
    await apply_profile(roro, SINGLE)
    await roro.settle(5.5)  # the check starts 5 s after boot

    await roro.switch("Sim Push H1", True)
    await roro.wait_alarm("ERROR: Limit Close Changed While Idle!", timeout=3)
    await roro.switch("Sim Push H1", False)  # before the close aux switch (40 %) changes as well
    await roro.settle(1.0)
    assert roro.all_relays_off()
    assert roro.alarm() == "ERROR: Limit Close Changed While Idle!"  # not replaced by the drift warning
    assert roro.status() == "INTERMEDIATE"


async def test_the_manual_motor_switch_and_a_sequence_are_no_change_while_idle(roro):
    await apply_profile(roro, SINGLE)
    await roro.settle(5.5)

    await roro.switch("Motor Open", True)
    await roro.settle(1.0)
    await roro.switch("Motor Open", False)
    await roro.settle(4.0)  # the roof stands still again, the 3 s after a movement are over
    assert roro.position(1) > 0.2
    assert "Idle" not in (roro.alarm() or "")

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=15)
    await roro.settle(4.0)
    assert roro.alarm() == "CLEAR"


async def test_an_impulse_drive_is_not_checked_while_idle(roro):
    """An impulse drive runs on by itself after its pulse and may have its own remote control. Leaving the limit
    without a motor relay on is still reported as a drift (a warning, the status becomes INTERMEDIATE)."""
    await apply_profile(roro, PAIR)
    await roro.settle(5.5)

    await roro.switch("Sim Push H1", True)
    await roro.settle(0.5)
    await roro.switch("Sim Push H1", False)
    await roro.settle(0.5)
    assert roro.alarm() == "WARNING: Roof drifted from CLOSE limit!"
    assert roro.status() == "INTERMEDIATE"
