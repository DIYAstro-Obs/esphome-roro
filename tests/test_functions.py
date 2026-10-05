"""Safety and convenience functions: warning delay and siren, auxiliary switches, unsafe inputs (arming
delay, cooldown, several channels, all actions), mount parked check and the wall buttons.

Simulated wiring of these tests (see profiles.py): relay 6 = siren, relays 6 and 7 are also used for the
auxiliary switches; input 4 = E-STOP, 5 = rain (unsafe 1), 6 = mount parked, 7 = wall button open.
"""
import time

import pytest

from profiles import Profile, apply_profile

pytestmark = pytest.mark.slow

SINGLE = Profile("single", "single")


def all_relays_off(r) -> bool:
    return not any(r.relay(n) for n in range(8))


async def free_inputs(roro):
    """Unmap the E-STOP, mount parked and wall button inputs so inputs 4, 6 and 7 can carry other signals."""
    await roro.select("E-Stop Input", "none")
    await roro.select("Mount Parked Input", "none")
    await roro.select("Wall Button Open Input", "none")


# --- warning delay and siren ---------------------------------------------------------------
@pytest.mark.parametrize("direction", ["open", "close"])
async def test_the_siren_sounds_during_the_warning_before_the_movement(roro, direction):
    await apply_profile(roro, SINGLE)
    await roro.select("Siren-Horn Relay", "phys_relay_6")
    await roro.switch("Enable Warning Siren", True)
    await roro.number("Warning Delay", 2)
    if direction == "close":
        roro.cover_open()
        await roro.wait_status("OPEN", timeout=25)
    t0 = time.monotonic()

    if direction == "open":
        roro.cover_open()
        await roro.wait_status("OPEN", timeout=25)
        motor = "Hardware Relay 0"
    else:
        roro.cover_close()
        await roro.wait_status("CLOSED", timeout=25)
        motor = "Hardware Relay 1"

    siren = roro.pulses("Hardware Relay 6", after=t0)
    assert len(siren) == 1, siren
    on, off = siren[0]
    assert off is not None and off - on == pytest.approx(2.0, abs=0.5)
    started = roro.first_on(motor, after=t0)
    assert started is not None and started >= off - 0.2  # the motor starts when the siren is over
    history = roro.status_history(after=t0)
    assert history.index("Warning...") < history.index("Opening..." if direction == "open" else "Closing...")


async def test_without_the_siren_switch_the_warning_time_runs_silently(roro):
    await apply_profile(roro, SINGLE)
    await roro.select("Siren-Horn Relay", "phys_relay_6")
    await roro.number("Warning Delay", 2)  # "Enable Warning Siren" stays off
    t0 = time.monotonic()

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    assert roro.pulses("Hardware Relay 6", after=t0) == []
    assert roro.first_on("Hardware Relay 0", after=t0) - t0 >= 1.5  # but the delay still runs


async def test_the_siren_without_a_relay_only_delays(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Enable Warning Siren", True)  # no siren relay mapped
    await roro.number("Warning Delay", 2)
    t0 = time.monotonic()

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    assert roro.pulses("Hardware Relay 6", after=t0) == []
    assert roro.first_on("Hardware Relay 0", after=t0) - t0 >= 1.5


async def test_no_warning_time_starts_the_motor_at_once(roro):
    await apply_profile(roro, SINGLE)  # Warning Delay 0
    t0 = time.monotonic()

    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 5, "motor on")

    assert roro.first_on("Hardware Relay 0", after=t0) - t0 < 1.0


@pytest.mark.parametrize("how", ["estop", "cover_stop"])
async def test_stopping_during_the_warning_silences_the_siren_and_cancels_the_movement(roro, how):
    await apply_profile(roro, SINGLE)
    await roro.select("Siren-Horn Relay", "phys_relay_6")
    await roro.switch("Enable Warning Siren", True)
    await roro.number("Warning Delay", 5)

    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 6", lambda v: v is True, 5, "siren on")
    await roro.settle(0.5)
    if how == "estop":
        await roro.sim_input(4, True)
    else:
        roro.cover_stop()
    await roro.wait_for("switch", "Hardware Relay 6", lambda v: v is False, 3, "siren off")

    await roro.settle(6.0)  # the warning time would have run out meanwhile
    assert roro.first_on("Hardware Relay 0") is None  # the motor never started
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert all_relays_off(roro)


# --- auxiliary switches ----------------------------------------------------------------------
async def test_auxiliary_switches_drive_their_relays(roro):
    await roro.select("Auxiliary Switch 1 - Relay", "phys_relay_6")
    await roro.select("Auxiliary Switch 2 - Relay", "phys_relay_7")

    await roro.switch("Auxiliary Switch 1", True)
    await roro.wait_for("switch", "Hardware Relay 6", lambda v: v is True, 3, "aux 1 relay on")
    assert not roro.relay(7)

    await roro.switch("Auxiliary Switch 2", True)
    await roro.wait_for("switch", "Hardware Relay 7", lambda v: v is True, 3, "aux 2 relay on")

    await roro.switch("Auxiliary Switch 1", False)
    await roro.wait_for("switch", "Hardware Relay 6", lambda v: v is False, 3, "aux 1 relay off")
    assert roro.relay(7)  # independent of aux 1


async def test_an_auxiliary_switch_without_a_relay_does_nothing(roro):
    await roro.switch("Auxiliary Switch 3", True)
    await roro.settle(0.5)
    assert all_relays_off(roro)
    assert roro.value("switch", "Auxiliary Switch 3") is True


async def test_stop_and_estop_leave_auxiliary_switches_alone(roro):
    await apply_profile(roro, SINGLE)
    await roro.select("Auxiliary Switch 1 - Relay", "phys_relay_7")
    await roro.switch("Auxiliary Switch 1", True)
    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 5, "motor on")

    await roro.sim_input(4, True)  # E-STOP
    await roro.settle(1.0)

    assert not roro.relay(0)
    assert roro.relay(7)  # a light or heater is not a roof motor


async def test_the_start_state_of_an_auxiliary_switch_is_applied_at_boot(roro):
    await roro.select("Auxiliary Switch 1 - Relay", "phys_relay_6")
    await roro.select("Auxiliary Switch 2 - Relay", "phys_relay_7")
    await roro.switch("Aux Switch 1 - Start ON", True)  # aux 2 keeps its default: off

    await roro.restart()

    await roro.wait_for("switch", "Hardware Relay 6", lambda v: v is True, 5, "aux 1 on after boot")
    assert roro.value("switch", "Auxiliary Switch 1") is True
    assert not roro.relay(7)
    assert roro.value("switch", "Auxiliary Switch 2") is False


async def test_an_auxiliary_switch_without_start_state_is_off_after_a_reboot(roro):
    await roro.select("Auxiliary Switch 1 - Relay", "phys_relay_6")
    await roro.switch("Auxiliary Switch 1", True)
    await roro.wait_for("switch", "Hardware Relay 6", lambda v: v is True, 3, "relay on")

    await roro.restart()

    await roro.settle(1.0)
    assert not roro.relay(6)
    assert roro.value("switch", "Auxiliary Switch 1") is False


# --- unsafe inputs: arming delay, cooldown, channels -------------------------------------------
@pytest.mark.parametrize("channel", [1, 2, 3, 4])
async def test_unsafe_inputs_report_off_from_the_start(roro, channel):
    """Not 'unknown' until the first arming: Home Assistant and automations see a definite state."""
    assert roro.value("binary_sensor", f"Unsafe Input {channel}") is False


async def test_an_unsafe_input_arms_after_its_arming_delay(roro):
    await apply_profile(roro, SINGLE)
    await roro.number("Unsafe 1 Arm Delay", 2)

    t0 = time.monotonic()
    await roro.sim_input(5, True)  # rain
    await roro.settle(1.0)
    assert roro.value("binary_sensor", "Unsafe Input 1") is False  # still within the arming delay

    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 4, "armed")
    armed = roro.when("binary_sensor", "Unsafe Input 1", True, after=t0)
    assert 1.5 <= armed - t0 <= 3.2


async def test_a_short_signal_does_not_arm_the_input(roro):
    await apply_profile(roro, SINGLE)
    await roro.number("Unsafe 1 Arm Delay", 3)
    t0 = time.monotonic()

    await roro.sim_input(5, True)
    await roro.settle(1.0)
    await roro.sim_input(5, False)  # gone before the arming delay ran out
    await roro.settle(4.0)

    assert not roro.ever("binary_sensor", "Unsafe Input 1", True, after=t0)


async def test_an_unsafe_input_stays_armed_for_its_cooldown(roro):
    await apply_profile(roro, SINGLE)
    await roro.number("Unsafe 1 Cooldown", 2)
    await roro.sim_input(5, True)
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")

    t_off = time.monotonic()
    await roro.sim_input(5, False)
    await roro.settle(1.0)
    assert roro.value("binary_sensor", "Unsafe Input 1") is True  # still armed during the cooldown

    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is False, 4, "cleared")
    cleared = roro.when("binary_sensor", "Unsafe Input 1", False, after=t_off)
    assert 1.5 <= cleared - t_off <= 3.2


async def test_signal_returning_during_the_cooldown_keeps_the_input_armed(roro):
    await apply_profile(roro, SINGLE)
    await roro.number("Unsafe 1 Cooldown", 2)
    await roro.sim_input(5, True)
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")

    await roro.sim_input(5, False)
    await roro.settle(1.0)
    await roro.sim_input(5, True)  # the signal is back, the cooldown restarts
    await roro.settle(3.0)

    assert roro.value("binary_sensor", "Unsafe Input 1") is True


@pytest.mark.parametrize("channel, input_n", [(1, 5), (2, 6), (3, 7), (4, 4)])
async def test_every_unsafe_channel_blocks_opening(roro, channel, input_n):
    await apply_profile(roro, SINGLE, unsafe_action="prevent_open")
    await free_inputs(roro)
    await roro.select(f"Unsafe Input {channel}", f"phys_input_{input_n}")
    await roro.number(f"Unsafe {channel} Arm Delay", 0)
    await roro.number(f"Unsafe {channel} Cooldown", 0)

    await roro.sim_input(input_n, True)
    await roro.wait_for("binary_sensor", f"Unsafe Input {channel}", lambda v: v is True, 3, "armed")
    roro.cover_open()
    await roro.wait_alarm("ERROR: Unsafe Condition!", timeout=5)
    assert all_relays_off(roro)

    await roro.sim_input(input_n, False)
    await roro.wait_for("binary_sensor", f"Unsafe Input {channel}", lambda v: v is False, 3, "cleared")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)  # free again


async def test_the_unsafe_channels_arm_independently(roro):
    await apply_profile(roro, SINGLE, unsafe_action="none")
    await free_inputs(roro)
    await roro.select("Unsafe Input 2", "phys_input_6")
    await roro.number("Unsafe 2 Arm Delay", 0)
    await roro.number("Unsafe 2 Cooldown", 0)

    await roro.sim_input(6, True)
    await roro.wait_for("binary_sensor", "Unsafe Input 2", lambda v: v is True, 3, "channel 2 armed")
    assert roro.value("binary_sensor", "Unsafe Input 1") is False  # channel 1 is not affected


# --- unsafe actions ---------------------------------------------------------------------------
async def test_action_none_ignores_the_unsafe_input(roro):
    await apply_profile(roro, SINGLE, unsafe_action="none")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    await roro.sim_input(5, True)  # rain: displayed only, nothing happens
    await roro.settle(8.0)

    assert roro.status() == "OPEN"
    assert roro.position(1) == pytest.approx(1.0, abs=0.02)
    await roro.sim_input(5, True)
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=25)  # and nothing stands in the way of a manual close


async def test_action_none_does_not_prevent_opening(roro):
    await apply_profile(roro, SINGLE, unsafe_action="none")
    await roro.sim_input(5, True)
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")

    roro.cover_open()

    await roro.wait_status("OPEN", timeout=25)


async def test_prevent_open_does_not_close_an_open_roof(roro):
    await apply_profile(roro, SINGLE, unsafe_action="prevent_open")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    await roro.sim_input(5, True)
    await roro.settle(8.0)  # more than one watchdog tick

    assert roro.status() == "OPEN"
    assert all_relays_off(roro)


async def test_auto_close_does_not_prevent_opening_but_closes_afterwards(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    await roro.sim_input(5, True)
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)  # opening is not prevented ...
    await roro.wait_status("CLOSED", timeout=30)  # ... but the watchdog closes the roof again
    assert "Auto-Close" in (roro.alarm() or "")


async def test_prevent_and_close_does_both(roro):
    await apply_profile(roro, SINGLE, unsafe_action="prevent_and_close")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    await roro.sim_input(5, True)
    await roro.wait_status("CLOSED", timeout=30)  # auto-close of the open roof
    roro.cover_open()
    await roro.wait_alarm("ERROR: Unsafe Condition!", timeout=5)  # and no opening while it rains
    await roro.settle(1.0)
    assert roro.status() == "CLOSED"


async def test_auto_close_does_not_run_for_an_already_closed_roof(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    await roro.sim_input(5, True)

    await roro.settle(12.0)  # two watchdog ticks

    assert roro.status() == "CLOSED"
    assert roro.first_on("Hardware Relay 1") is None  # no close movement was started
    assert all_relays_off(roro)


async def test_a_blocked_auto_close_leaves_the_status_alone(roro):
    """Without limit switches the status cannot heal itself: the watchdog must not leave it on a
    transient value when its close is refused (mount not parked)."""
    await apply_profile(roro, SINGLE, unsafe_action="auto_close", limits=False)
    await roro.switch("Require Mount Parked", True)
    await roro.switch("Require Mount Parked for Auto-Close", True)  # so that the close is refused
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)
    await roro.sim_input(6, False)
    await roro.settle(0.6)

    await roro.sim_input(5, True)  # rain
    await roro.settle(12.0)

    assert roro.status() == "OPEN"
    assert roro.alarm() == "ERROR: Mount Not Parked!"


async def test_the_watchdog_does_not_disturb_a_running_movement(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    await roro.number("Warning Delay", 6)  # a long sequence that spans a watchdog tick
    await roro.sim_input(5, True)
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=30)

    assert roro.first_on("Hardware Relay 1") is None  # no close was started during the opening


# --- mount parked check -----------------------------------------------------------------------
async def test_closing_is_allowed_when_the_mount_is_parked(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Require Mount Parked", True)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    roro.cover_close()  # the mount stays parked (input 6 is on)

    await roro.wait_status("CLOSED", timeout=25)


async def test_parking_is_not_checked_when_it_is_not_required(roro):
    await apply_profile(roro, SINGLE)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)
    await roro.sim_input(6, False)  # mount not parked, but "Require Mount Parked" is off

    roro.cover_close()

    await roro.wait_status("CLOSED", timeout=25)


async def test_an_unmapped_mount_input_counts_as_parked(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Require Mount Parked", True)
    await roro.select("Mount Parked Input", "none")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    roro.cover_close()

    await roro.wait_status("CLOSED", timeout=25)


async def test_rain_closes_the_roof_over_an_unparked_mount_by_default(roro):
    """Weather protection comes first: the automatic close ignores 'Require Mount Parked' unless
    'Require Mount Parked for Auto-Close' is on. The alarm says that the mount was not parked."""
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    await roro.switch("Require Mount Parked", True)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)
    await roro.sim_input(6, False)  # mount leaves the park position
    await roro.settle(0.6)

    await roro.sim_input(5, True)  # rain
    await roro.wait_status("CLOSED", timeout=30)

    assert roro.alarm() == "Auto-Close: Unsafe! (mount NOT parked)"


async def test_the_parked_check_can_also_apply_to_the_automatic_close(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    await roro.switch("Require Mount Parked", True)
    await roro.switch("Require Mount Parked for Auto-Close", True)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)
    await roro.sim_input(6, False)
    await roro.settle(0.6)

    await roro.sim_input(5, True)  # rain, but the mount is not parked
    await roro.settle(12.0)  # the watchdog retries every 5 s

    assert roro.status() == "OPEN"
    assert roro.position(1) == pytest.approx(1.0, abs=0.02)
    assert roro.alarm() == "ERROR: Mount Not Parked!"


async def test_a_manual_close_still_needs_the_parked_mount_in_rain(roro):
    await apply_profile(roro, SINGLE)  # no auto action: rain is only displayed
    await roro.switch("Require Mount Parked", True)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)
    await roro.sim_input(6, False)
    await roro.sim_input(5, True)
    await roro.settle(0.6)

    roro.cover_close()  # an operator's close is not an automatic close

    await roro.wait_alarm("ERROR: Mount Not Parked!", timeout=5)
    await roro.settle(1.0)
    assert roro.status() == "OPEN"


# --- wall buttons ----------------------------------------------------------------------------
async def test_the_wall_button_closes_the_roof(roro):
    await apply_profile(roro, SINGLE)
    await roro.select("Mount Parked Input", "none")
    await roro.select("Wall Button Close Input", "phys_input_6")
    await roro.sim_input(6, False)  # the profile left input 6 on (mount parked)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    await roro.sim_input(6, True)  # button pressed
    await roro.sim_input(6, False)

    await roro.wait_status("CLOSED", timeout=25)


async def test_the_wall_buttons_are_refused_while_the_estop_is_locked(roro):
    await apply_profile(roro, SINGLE)
    await roro.sim_input(4, True)  # E-STOP
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)
    await roro.sim_input(4, False)

    await roro.sim_input(7, True)  # wall button open
    await roro.sim_input(7, False)
    await roro.settle(2.0)

    assert roro.status() in ("CLOSED", "STOPPED")
    assert all_relays_off(roro)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
