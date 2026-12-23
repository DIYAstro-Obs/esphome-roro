"""Reboot without Home Assistant (core/reboot_without_ha.yaml): "Reboot Without Home Assistant" replaces the timer of
ESPHome, which reboots after 15 minutes without an API client even while the roof moves.

The test client is the only API client, so disconnecting it is "Home Assistant is gone". One minute is one second in
the simulation (RORO_MINUTE_MS), and a reboot ends the program.
"""
import time

import pytest

import wiring
from profiles import SINGLE, apply_profile

pytestmark = pytest.mark.slow

SETTING = "Reboot Without Home Assistant"
OVERRIDE = "Unsafe Inputs Override"


async def stays_up(roro, seconds: float):
    await roro.settle(seconds)
    assert roro.running(), f"unexpected reboot\n--- program log ---\n{roro.log_tail()}"


async def test_a_new_device_never_reboots_by_itself(roro):
    await apply_profile(roro, SINGLE)
    assert roro.value("number", SETTING) == 0

    await roro.disconnect()
    await stays_up(roro, 5)


async def test_it_reboots_after_the_time_and_keeps_the_setting(roro):
    await apply_profile(roro, SINGLE)
    await roro.number(SETTING, 3)
    await roro.settle(1.5)  # preferences are written 1 s after a change

    await roro.disconnect()
    assert 2.0 <= await roro.wait_reboot(8) <= 5.5

    await roro.start()
    await roro.wait_status("CLOSED", timeout=3)
    assert roro.value("number", SETTING) == 3


async def test_a_connection_keeps_it_up_and_starts_the_time_again(roro):
    await apply_profile(roro, SINGLE)
    await roro.number(SETTING, 4)
    await stays_up(roro, 6)  # connected for longer than the time

    for _ in range(2):  # twice 2.5 s without a connection are more than 4 s, but not in one piece
        await roro.disconnect()
        await stays_up(roro, 2.5)
        await roro.connect()

    await roro.disconnect()
    await roro.wait_reboot(9)


async def test_a_movement_ends_before_the_reboot(roro):
    """The time is over during the warning time already; the roof still opens to its limit."""
    await apply_profile(roro, SINGLE)
    await roro.number(SETTING, 1)
    await roro.number("Warning Delay", 3)
    roro.cover_open()
    await roro.wait_status("Warning...", timeout=3)

    t0 = time.monotonic()
    await roro.disconnect()
    await roro.wait_reboot(15)

    assert time.monotonic() - t0 >= 5.5  # 3 s warning, then 3 s travel
    before, reboot, _ = roro.log_tail(400).partition("Home Assistant not connected")
    assert reboot
    # the power relay is on during the travel: it was switched on, and off again before the reboot
    assert "turned OFF" in before.split("Power Relay (H1) turned ON")[-1]
    assert "Power Relay (H1) turned ON" in before


async def test_a_manual_motor_switch_holds_the_reboot(roro):
    await apply_profile(roro, SINGLE)
    await roro.number(SETTING, 1)
    await roro.switch("Sim Stuck", True)  # the motor runs on, no limit switch ends it
    await roro.switch("Motor Open", True)

    await roro.disconnect()
    await stays_up(roro, 4)

    await roro.connect()
    await roro.switch("Motor Open", False)
    await roro.disconnect()
    await roro.wait_reboot(6)


async def test_the_estop_lock_holds_the_reboot(roro):
    """The lock is not stored: a reboot would clear it although nobody pressed the reset."""
    await apply_profile(roro, SINGLE)
    await roro.number(SETTING, 1)
    await roro.sim_input(wiring.ESTOP_INPUT, True)
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)
    await roro.sim_input(wiring.ESTOP_INPUT, False)

    await roro.disconnect()
    await stays_up(roro, 4)

    await roro.connect()
    assert roro.alarm() == "E-STOP ACTIVE"
    await roro.press("Reset E-STOP Lockout")
    await roro.disconnect()
    await roro.wait_reboot(6)


async def test_a_drive_fault_holds_the_reboot(roro):
    """After a drive fault the automatic close waits for a person; a reboot would drive the jammed roof again."""
    await apply_profile(roro, SINGLE)
    await roro.number(SETTING, 1)
    await roro.number("Limit Release Time", 2)  # (the aux switch of the model releases after 1.2 s of travel)
    await roro.switch("Sim Stuck", True)
    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Close Not Released!", timeout=6)

    await roro.disconnect()
    await stays_up(roro, 4)

    await roro.connect()
    await roro.switch("Sim Stuck", False)
    roro.cover_open()  # a person starts a movement: the fault is cleared
    await roro.wait_status("OPEN", timeout=20)
    await roro.disconnect()
    await roro.wait_reboot(6)


async def test_the_unsafe_inputs_override_holds_the_reboot_until_it_ends(roro):
    """The override is off after a restart, so a reboot would close an open roof on a failed sensor."""
    await apply_profile(roro, SINGLE)
    await roro.number(SETTING, 1)
    await roro.number("Unsafe Override Duration", 5)
    await roro.switch(OVERRIDE, True)

    await roro.disconnect()
    await stays_up(roro, 3.5)
    await roro.wait_reboot(6)
