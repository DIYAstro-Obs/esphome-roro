"""Behaviour of the roof sequences against the simulated roof.

The basic open/close and the start timing run for every drive type (relay, impulse pair, impulse
toggle) and roof mode; the other scenarios use the relay drive (impulse specifics are in
test_impulse_modes.py). Every test runs against a freshly booted controller. The `roro` fixture
also fails a test when both relays of one roof half were ever on at the same time.
"""
import time

import pytest

from profiles import ALL_PROFILES, DUAL_SYNC, NCCTL, SINGLE, SPARSE, Profile, apply_profile, replace

pytestmark = pytest.mark.slow

DRIVES = ["relay", "pair", "toggle"]

IMPULSE_S = 0.3  # impulse duration set by the profiles; the second half starts after the first impulse


@pytest.mark.parametrize("profile", ALL_PROFILES, ids=lambda p: p.id)
async def test_open_and_close(roro, profile):
    await apply_profile(roro, profile)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.3)
    for half in range(1, profile.halves + 1):
        assert roro.position(half) == pytest.approx(1.0, abs=0.02)
    assert roro.all_relays_off()

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.3)
    for half in range(1, profile.halves + 1):
        assert roro.position(half) == pytest.approx(0.0, abs=0.02)
    assert roro.all_relays_off()


@pytest.mark.parametrize("drive", DRIVES)
async def test_stagger_starts_second_half_later(roro, drive):
    profile = Profile(f"dual_stagger-{drive}", "dual_stagger", drive)
    await apply_profile(roro, profile)
    await roro.number("Stagger Delay (2nd Half)", 2)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    h1 = roro.first_on(f"Hardware Relay {profile.open_relay(1)}", after=t0)
    h2 = roro.first_on(f"Hardware Relay {profile.open_relay(2)}", after=t0)
    assert h1 is not None and h2 is not None
    # an impulse drive finishes the first impulse before the stagger delay starts
    assert h2 - h1 == pytest.approx(2.0 + (IMPULSE_S if profile.impulse else 0.0), abs=0.7)


@pytest.mark.parametrize("drive", DRIVES)
async def test_dual_sync_starts_both_halves_together(roro, drive):
    profile = Profile(f"dual_sync-{drive}", "dual_sync", drive)
    await apply_profile(roro, profile)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    h1 = roro.first_on(f"Hardware Relay {profile.open_relay(1)}", after=t0)
    h2 = roro.first_on(f"Hardware Relay {profile.open_relay(2)}", after=t0)
    assert h1 is not None and h2 is not None
    # relay drive: at once; impulse drive: the second impulse follows the first one
    assert abs(h2 - h1) < (0.5 + (IMPULSE_S if profile.impulse else 0.0))


@pytest.mark.parametrize("direction", ["open", "close"])
async def test_the_cover_reports_the_movement_from_the_warning_phase_on(roro, direction):
    """Clients (Home Assistant, the ASCOM Alpaca Dome) see "opening" / "closing" as soon as the command is
    accepted, also during the warning time, and "idle" again when the roof stands on its limit."""
    await apply_profile(roro, SINGLE)
    await roro.number("Warning Delay", 3)
    if direction == "close":
        roro.cover_open()
        await roro.wait_status("OPEN", timeout=30)
        await roro.settle(0.5)
    t0 = time.monotonic()

    if direction == "open":
        roro.cover_open()
        expected, final = "IS_OPENING", "OPEN"
    else:
        roro.cover_close()
        expected, final = "IS_CLOSING", "CLOSED"
    await roro.wait_status("Warning...", timeout=5)
    assert roro.cover_operation() == expected
    assert roro.all_relays_off()  # the warning time: the motor has not started yet

    await roro.wait_status(final, timeout=30)
    await roro.settle(0.5)
    assert roro.cover_operation() == "IDLE"
    assert set(roro.cover_operations(after=t0)) == {"IDLE", expected}


@pytest.mark.parametrize("how", ["estop", "cover_stop"])
async def test_a_stop_during_the_warning_phase_ends_the_cover_operation(roro, how):
    await apply_profile(roro, SINGLE)
    await roro.number("Warning Delay", 5)
    roro.cover_open()
    await roro.wait_status("Warning...", timeout=5)
    assert roro.cover_operation() == "IS_OPENING"

    if how == "estop":
        await roro.sim_input(4, True)
    else:
        roro.cover_stop()
    await roro.settle(1.0)

    assert roro.cover_operation() == "IDLE"
    assert roro.all_relays_off()
    await roro.settle(5.0)  # the warning time would have run out meanwhile
    assert roro.cover_operation() == "IDLE"
    assert roro.first_on("Hardware Relay 0") is None


async def test_a_refused_command_never_makes_the_cover_move(roro):
    """The cover only reports a movement once the checks have passed (here: unsafe condition)."""
    await apply_profile(roro, SINGLE, unsafe_action="prevent_open")
    await roro.sim_input(5, True)  # rain
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")
    t0 = time.monotonic()

    roro.cover_open()
    await roro.wait_alarm("ERROR: Unsafe Condition!", timeout=5)
    await roro.settle(1.0)

    assert roro.cover_operations(after=t0) in ([], ["IDLE"])
    assert roro.cover_operation() == "IDLE"


async def test_power_relay_delay_is_skipped_without_a_power_relay(roro):
    await apply_profile(roro, replace(SPARSE, id="dual_sync-sparse", roof_mode="dual_sync"))
    assert not roro.has("number", "Power Relay Delay")  # no power relay is wired: nothing to wait for, no setting

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    h1 = roro.first_on("Hardware Relay 0", after=t0)
    h2 = roro.first_on("Hardware Relay 2", after=t0)
    assert h1 is not None and h2 is not None
    assert h1 - t0 < 1.5  # the motor starts right away (no 2 s wait)
    assert abs(h2 - h1) < 0.5  # dual_sync: both halves start together


async def test_power_relay_delay_applies_with_a_power_relay(roro):
    await apply_profile(roro, SINGLE)  # power relay 4 is wired
    await roro.number("Power Relay Delay", 1)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    power = roro.first_on("Hardware Relay 4", after=t0)
    motor = roro.first_on("Hardware Relay 0", after=t0)
    assert power is not None and motor is not None
    assert motor - power == pytest.approx(1.0, abs=0.5)  # motor starts after the power-on delay
    assert not roro.relay(4)  # power relay is off again after the travel


@pytest.mark.parametrize("drive", DRIVES)
@pytest.mark.parametrize("how", ["estop", "cover_stop"])
async def test_stop_during_the_stagger_delay_never_starts_the_second_half(roro, drive, how):
    """The second half is started by a script that waits for the stagger delay; a stop has to cancel it,
    otherwise the second half would start after the stop (or the E-STOP)."""
    profile = Profile(f"dual_stagger-{drive}", "dual_stagger", drive)
    await apply_profile(roro, profile)
    await roro.number("Stagger Delay (2nd Half)", 4)

    roro.cover_open()
    await roro.wait_for(
        "switch", f"Hardware Relay {profile.open_relay(1)}", lambda v: v is True, 10, "first half started"
    )
    await roro.settle(1.0)  # the second half is still waiting
    if how == "estop":
        await roro.sim_input(4, True)
    else:
        roro.cover_stop()

    await roro.settle(7.0)  # longer than the stagger delay

    assert roro.first_on(f"Hardware Relay {profile.open_relay(2)}") is None
    assert roro.position(2) == pytest.approx(0.0, abs=0.02)


async def test_manual_motor_switches_are_interlocked(roro):
    """The motor switches are visible in Home Assistant as the manual override: switching one
    direction on drops the opposite direction first (the `roro` fixture also fails the test when both
    relays of a half were ever on together)."""
    await apply_profile(roro, SINGLE)

    await roro.switch("Motor Open", True)
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 3, "open relay on")
    await roro.settle(1.0)  # off the close limit far enough that Motor Close does not reach it at once

    await roro.switch("Motor Close", True)
    await roro.wait_for("switch", "Hardware Relay 1", lambda v: v is True, 3, "close relay on")
    assert not roro.relay(0)
    assert roro.value("switch", "Motor Open") is False
    assert roro.value("switch", "Motor Close") is True

    await roro.switch("Motor Close", False)
    await roro.wait_for("switch", "Hardware Relay 1", lambda v: v is False, 3, "close relay off")
    await roro.wait_for("switch", "Hardware Relay 4", lambda v: v is False, 3, "power relay off")
    assert roro.all_relays_off()


async def test_a_manual_motor_switch_switches_the_power_relay(roro):
    """A power relay (e.g. a main contactor) feeds the motors, the roof model only moves with it: the manual switch
    switches it on first and waits the power delay, and switches it off the delay after the motor."""
    await apply_profile(roro, SINGLE)  # power relay 4 is wired
    await roro.number("Power Relay Delay", 1)

    t0 = time.monotonic()
    await roro.switch("Motor Open", True)
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 4, "open relay on")
    power = roro.first_on("Hardware Relay 4", after=t0)
    motor = roro.first_on("Hardware Relay 0", after=t0)
    assert power is not None
    assert motor - power == pytest.approx(1.0, abs=0.5)  # motor starts after the power-on delay
    await roro.settle(1.0)
    assert roro.position(1) > 0.1  # the roof moves

    await roro.switch("Motor Open", False)
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is False, 3, "open relay off")
    assert roro.relay(4)  # the power relay follows after the delay
    await roro.wait_for("switch", "Hardware Relay 4", lambda v: v is False, 3, "power relay off")
    assert roro.all_relays_off()


async def test_stop_during_the_power_delay_cancels_a_manual_start(roro):
    await apply_profile(roro, SINGLE)
    await roro.number("Power Relay Delay", 2)

    roro.switch_command("Motor Open", True)
    await roro.wait_for("switch", "Hardware Relay 4", lambda v: v is True, 3, "power relay on")
    roro.cover_stop()
    await roro.settle(3.0)  # longer than the power delay

    assert roro.first_on("Hardware Relay 0") is None
    assert roro.all_relays_off()
    assert roro.value("switch", "Motor Open") is False


async def test_the_power_relay_of_each_half_follows_its_own_manual_switches(roro):
    await apply_profile(roro, DUAL_SYNC)  # power relays 4 (half 1) and 5 (half 2), no power delay

    await roro.switch("Motor Open (Half 1)", True)
    await roro.switch("Motor Open (Half 2)", True)
    await roro.wait_for("switch", "Hardware Relay 2", lambda v: v is True, 3, "half 2 open relay on")
    assert roro.relay(0) and roro.relay(4) and roro.relay(5)

    await roro.switch("Motor Open (Half 1)", False)
    await roro.wait_for("switch", "Hardware Relay 4", lambda v: v is False, 3, "half 1 power relay off")
    assert roro.relay(2) and roro.relay(5)  # half 2 keeps running

    await roro.switch("Motor Open (Half 2)", False)
    await roro.wait_for("switch", "Hardware Relay 5", lambda v: v is False, 3, "half 2 power relay off")
    assert roro.all_relays_off()


async def test_a_manual_motor_switch_stops_at_its_limit(roro):
    """The override switches itself off when its limit switch reports the end while it runs."""
    await apply_profile(roro, SINGLE)  # the roof starts closed

    await roro.switch("Motor Open", True)
    await roro.wait_for("switch", "Motor Open", lambda v: v is False, 8, "Motor Open off at the limit")
    assert roro.position(1) == pytest.approx(1.0, abs=0.05)
    assert roro.value("binary_sensor", "Limit Open") is True
    await roro.wait_for("switch", "Hardware Relay 4", lambda v: v is False, 3, "power relay off")
    assert roro.all_relays_off()
    assert "ERROR" not in (roro.alarm() or "")


async def test_a_manual_move_raises_no_drift_warning(roro):
    """Leaving a limit with a manual motor switch is no drift: the status changes without a warning."""
    await apply_profile(roro, SINGLE)  # closed

    await roro.switch("Motor Open", True)
    await roro.wait_status("INTERMEDIATE", timeout=3)
    assert "drifted" not in (roro.alarm() or ""), roro.alarm()
    await roro.wait_for("switch", "Motor Open", lambda v: v is False, 8, "Motor Open off at the limit")
    await roro.wait_status("OPEN", timeout=2)
    assert "drifted" not in (roro.alarm() or ""), roro.alarm()


async def test_a_manual_motor_switch_runs_on_from_a_limit_that_already_reports_the_end(roro):
    """Only the change counts: a limit switch that is on when the override starts (e.g. a stuck one) does not
    stop it, it runs until it is switched off."""
    await apply_profile(roro, SINGLE)  # closed: Limit Close is on

    await roro.switch("Motor Close", True)
    await roro.settle(1.5)
    assert roro.value("switch", "Motor Close") is True
    assert roro.relay(1)

    await roro.switch("Motor Close", False)
    await roro.wait_for("switch", "Hardware Relay 4", lambda v: v is False, 3, "power relay off")
    assert roro.all_relays_off()


async def test_motor_switches_start_off_after_a_reboot(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Motor Open", True)
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 3, "open relay on")

    await roro.restart()

    assert roro.value("switch", "Motor Open") is False  # never restored as ON
    assert roro.all_relays_off()


async def test_stop_command_halts_the_roof(roro):
    await apply_profile(roro, SINGLE)

    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
    await roro.settle(0.5)
    roro.cover_stop()
    await roro.wait_stopped()

    assert roro.all_relays_off()
    assert 0.0 < roro.position(1) < 1.0


async def test_roof_jammed_midway_is_reported(roro):
    await apply_profile(roro, SINGLE)

    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
    await roro.settle(1.5)  # past the close aux switch (40 %): the start position is left, the release check is done
    await roro.switch("Sim Stuck", True)  # roof jams halfway, the open limit is never reached

    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    await roro.wait_stopped()  # not on a limit switch: INTERMEDIATE
    assert roro.all_relays_off()
    assert 0.0 < roro.position(1) < 1.0


async def test_roof_that_never_leaves_the_limit_stays_closed(roro):
    """The close switch does not release within the Limit Release Time (3 s): the drive is stopped long before the
    travel time (5 s) is over."""
    await apply_profile(roro, SINGLE)
    await roro.switch("Sim Stuck", True)  # roof does not move at all

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Close Not Released!", timeout=10)
    started = roro.first_on("Hardware Relay 0", after=t0)
    assert started is not None
    assert 2.5 <= time.monotonic() - started <= 4.5
    await roro.settle(0.5)
    assert roro.status() == "CLOSED"  # the close limit switch still reports the roof as closed
    assert roro.all_relays_off()


async def test_stop_right_after_start_raises_no_drift_warning(roro):
    """A stop just after the roof left the limit must not produce a 'drifted from limit' warning (and
    must not replace the E-STOP alarm)."""
    await apply_profile(roro, SINGLE)

    for _ in range(3):
        roro.cover_open()
        await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
        roro.cover_stop()
        await roro.settle(1.2)
        assert "drifted" not in (roro.alarm() or ""), roro.alarm()
        assert roro.all_relays_off()

        roro.cover_close()
        await roro.wait_status("CLOSED", timeout=20)


async def test_a_limit_lost_right_after_arriving_raises_the_drift_warning(roro):
    """The roof springs back off the limit it has just reached (or the switch is loose): a drift, although it is within
    the 3 s after the movement. Only a movement away from a limit is no drift."""
    await apply_profile(roro, SINGLE)  # closed
    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
    await roro.settle(1.0)
    roro.cover_stop()
    await roro.wait_stopped()
    await roro.settle(3.5)  # the 3 s after the opening are over

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=15)
    await roro.switch("Sim Push H1", True)  # pushed off the close limit right away
    await roro.wait_alarm("WARNING: Roof drifted from CLOSE limit!", timeout=2)
    await roro.switch("Sim Push H1", False)
    assert roro.status() == "INTERMEDIATE"


async def test_a_reversing_roof_gets_a_pause_between_the_directions(roro):
    """Close while the roof opens: the open relay is off for 300 ms before the close relay comes on (H-bridge), also
    with Warning Delay 0 and Power Relay Delay 0 (the test timing of the profiles)."""
    await apply_profile(roro, SINGLE)
    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
    await roro.settle(1.0)

    t0 = time.monotonic()
    roro.cover_close()
    await roro.wait_for("switch", "Hardware Relay 1", lambda v: v is True, 5, "close relay on")
    off = roro.when("switch", "Hardware Relay 0", False, after=t0)
    on = roro.first_on("Hardware Relay 1", after=t0)
    assert off is not None and on is not None
    # (the API batches state reports, so the measured pause can be up to ~0.1 s shorter)
    assert on - off >= 0.2, f"the close relay came on {on - off:.3f} s after the open relay went off"
    await roro.wait_status("CLOSED", timeout=15)


async def test_estop_stops_and_locks_until_reset(roro):
    await apply_profile(roro, SINGLE)

    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
    await roro.settle(0.5)  # the roof has left its limit switch (a roof that still stands on it stays CLOSED)
    await roro.sim_input(4, True)  # E-STOP pressed (input is active-high in the simulation)
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)
    await roro.wait_stopped()
    assert roro.all_relays_off()

    # while locked, new commands are refused
    await roro.sim_input(4, False)
    roro.cover_open()
    await roro.settle(1.5)
    assert roro.all_relays_off()
    assert roro.alarm() == "E-STOP ACTIVE"

    await roro.press("Reset E-STOP Lockout")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)


async def test_estop_reset_is_refused_while_the_input_is_active(roro):
    await apply_profile(roro, SINGLE)

    await roro.sim_input(4, True)  # E-STOP pressed
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)

    await roro.press("Reset E-STOP Lockout")  # still pressed: refused
    await roro.wait_alarm("E-STOP ACTIVE: release the E-STOP first", timeout=3)
    roro.cover_open()
    await roro.settle(1.5)
    assert roro.all_relays_off()
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)

    await roro.sim_input(4, False)  # released
    await roro.press("Reset E-STOP Lockout")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)


async def test_an_estop_that_is_active_at_boot_locks_the_controller(roro):
    await apply_profile(roro, SINGLE)

    await roro.restart(RORO_SIM_IN_4=1)  # the E-STOP button is pressed while the controller boots

    await roro.wait_alarm("E-STOP ACTIVE", timeout=5)
    roro.cover_open()
    await roro.settle(1.5)
    assert roro.all_relays_off()
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    # the first value of the alarm after the boot does not cover the E-STOP, not even for a moment
    assert not roro.ever("text_sensor", "Alarm Status", "CLEAR", after=roro.started_at)
    await roro.press("Reset E-STOP Lockout")  # still pressed: refused
    await roro.wait_alarm("E-STOP ACTIVE: release the E-STOP first", timeout=3)


async def test_an_open_nc_estop_loop_at_boot_locks_the_controller(roro):
    await apply_profile(roro, NCCTL)

    await roro.restart(RORO_SIM_IN_4=0)  # NC loop open (wire broken): active

    await roro.wait_alarm("E-STOP ACTIVE", timeout=5)
    roro.cover_open()
    await roro.settle(1.5)
    assert roro.all_relays_off()


async def test_a_wall_button_that_is_held_at_boot_does_nothing(roro):
    """Only a press while the controller runs counts: a stuck button must not open the roof at boot."""
    await apply_profile(roro, SINGLE)

    await roro.restart(RORO_SIM_IN_7=1)
    await roro.settle(3.0)

    assert roro.status() == "CLOSED"
    assert roro.all_relays_off()


async def test_default_policy_closes_a_half_open_roof_in_rain(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    assert roro.value("select", "Watchdog: Unknown State Policy") == "treat_as_open"

    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
    await roro.settle(1.0)
    roro.cover_stop()  # roof stands halfway, status INTERMEDIATE
    await roro.wait_stopped()
    await roro.settle(1.0)

    await roro.sim_input(5, True)  # rain
    await roro.wait_status("CLOSED", timeout=30)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)


async def test_policy_ignore_leaves_a_half_open_roof_alone(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    await roro.select("Watchdog: Unknown State Policy", "ignore")

    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "motor running")
    await roro.settle(1.0)
    roro.cover_stop()
    await roro.wait_stopped()
    await roro.settle(1.0)

    await roro.sim_input(5, True)  # rain, the watchdog checks every 5 s
    await roro.settle(12.0)
    assert roro.status() == "INTERMEDIATE"
    assert roro.all_relays_off()
    assert 0.0 < roro.position(1) < 1.0


async def test_unsafe_input_prevents_opening(roro):
    await apply_profile(roro, SINGLE, unsafe_action="prevent_open")

    await roro.sim_input(5, True)  # rain
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")  # arm delay 0
    roro.cover_open()
    await roro.wait_alarm("ERROR: Unsafe Condition!", timeout=5)
    await roro.settle(1.0)
    assert roro.all_relays_off()
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)


async def test_mount_not_parked_blocks_closing(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Require Mount Parked", True)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.sim_input(6, False)  # mount leaves the park position
    await roro.settle(0.6)
    roro.cover_close()
    await roro.wait_alarm("ERROR: Mount Not Parked!", timeout=5)
    await roro.settle(1.0)
    assert roro.all_relays_off()
    assert roro.position(1) == pytest.approx(1.0, abs=0.02)


async def test_rain_while_open_closes_the_roof(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.sim_input(5, True)  # rain; the watchdog checks every 5 s
    await roro.wait_status("CLOSED", timeout=30)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)


async def test_wall_button_opens_the_roof(roro):
    await apply_profile(roro, SINGLE)

    await roro.sim_input(7, True)
    await roro.sim_input(7, False)
    await roro.wait_status("OPEN", timeout=20)
