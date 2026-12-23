"""Regression tests for the bugs found in the review of 2026-10-05 (all fixed).

BUG-1  An aborted sequence (unsafe condition, mount not parked) left the status on "Pre-Check...".
BUG-2  After a reboot the status stayed "INTERMEDIATE" instead of following the limit switches,
       so the auto-close watchdog did not act on an open roof (with what is today
       `Unsafe While Open: close_if_fully_open`).
BUG-3  The NC setting of an input was ignored for the E-STOP and the wall buttons.

Found later:
BUG-4  After a reboot "Alarm Status" had no value until the first movement, so a rule on "Alarm Status is not
       CLEAR" reported an alarm. (Its first value does not cover an E-STOP or a limit switch conflict at boot:
       test_roof_motion.py and test_limit_monitoring.py.)
"""
import pytest

from profiles import ALL_PROFILES, DUAL_SYNC, NCCTL, NOLIMITS, SINGLE, apply_profile, skip_in_quick_run

pytestmark = pytest.mark.slow

# the installation that has every operating value (two halves, stagger, impulse drive, power relays, siren,
# mount parked, unsafe inputs): a device only has the values its wiring needs
EVERYTHING = next(p for p in ALL_PROFILES if p.id == "dual_stagger-pair")


# --- supporting check: the reboot tests below rely on it -----------------------------------
async def test_configuration_survives_a_reboot(roro):
    await apply_profile(roro, SINGLE, while_open="close")
    await roro.number("Warning Delay", 4)

    await roro.restart()

    assert roro.value("select", "Unsafe While Open") == "close"
    assert roro.value("number", "Warning Delay") == pytest.approx(4.0)


DEFAULTS = {
    ("number", "Stagger Delay (2nd Half)"): 3,
    ("number", "Warning Delay"): 5,
    ("number", "Impulse Duration (Half 1)"): 500,
    ("number", "Impulse Duration (Half 2)"): 500,
    ("number", "Power Relay Delay"): 1,
    ("number", "Reboot Without Home Assistant"): 0,
    ("number", "Travel Time Open (Half 1)"): 60,
    ("number", "Travel Time Close (Half 1)"): 60,
    ("number", "Travel Time Open (Half 2)"): 60,
    ("number", "Travel Time Close (Half 2)"): 60,
    **{("number", f"Unsafe {n} Arm Delay"): 10 for n in range(1, 5)},
    **{("number", f"Unsafe {n} Cooldown"): 60 for n in range(1, 5)},
    ("select", "Unsafe Before Opening"): "allow",
    ("select", "Unsafe While Opening"): "continue",
    ("select", "Unsafe While Open"): "nothing",
}


@pytest.mark.parametrize("key", list(DEFAULTS), ids=lambda k: k[1])
async def test_documented_defaults_after_the_first_boot(roro, key):
    """A fresh device starts with the documented defaults (initial_value / initial_option of the
    restoring template entities)."""
    domain, name = key
    expected = DEFAULTS[key]
    skip_in_quick_run(EVERYTHING)
    await roro.use(EVERYTHING)  # a new device without stored values, with every operating value
    if domain == "number":
        assert roro.value(domain, name) == pytest.approx(expected)
    else:
        assert roro.value(domain, name) == expected


async def test_changed_values_win_over_the_defaults_after_a_reboot(roro):
    skip_in_quick_run(EVERYTHING)
    await roro.use(EVERYTHING)
    await roro.number("Warning Delay", 7)
    await roro.number("Unsafe 2 Cooldown", 90)
    await roro.select("Unsafe While Open", "close_if_fully_open")

    await roro.restart()

    assert roro.value("number", "Warning Delay") == pytest.approx(7)
    assert roro.value("number", "Unsafe 2 Cooldown") == pytest.approx(90)
    assert roro.value("select", "Unsafe While Open") == "close_if_fully_open"
    assert roro.value("number", "Stagger Delay (2nd Half)") == pytest.approx(3)  # untouched: default


# --- BUG-1: an aborted sequence must give the previous status back -------------------------
async def test_aborted_close_keeps_previous_status(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Require Mount Parked", True)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.sim_input(6, False)
    await roro.settle(0.6)
    roro.cover_close()
    await roro.wait_alarm("ERROR: Mount Not Parked!", timeout=5)
    await roro.settle(0.5)

    assert roro.status() == "OPEN"  # roof is still open, auto-close must stay armed


async def test_aborted_open_keeps_previous_status(roro):
    await apply_profile(roro, SINGLE, before_opening="prevent")
    await roro.sim_input(5, True)
    await roro.settle(0.6)
    roro.cover_open()
    await roro.wait_alarm("ERROR: Unsafe Condition!", timeout=5)
    await roro.settle(0.5)

    assert roro.status() == "CLOSED"


async def test_aborted_close_without_limit_switches_keeps_previous_status(roro):
    """Without limit switches the status cannot follow the hardware, so restoring it is essential."""
    await apply_profile(roro, NOLIMITS, mark_closed=False)
    await roro.switch("Require Mount Parked", True)
    await roro.press("Override: Mark Roof as OPEN")
    await roro.wait_status("OPEN", timeout=3)

    await roro.sim_input(6, False)
    await roro.settle(0.6)
    roro.cover_close()
    await roro.wait_alarm("ERROR: Mount Not Parked!", timeout=5)
    await roro.settle(0.5)

    assert roro.status() == "OPEN"


# --- BUG-2: the status follows the limit switches ------------------------------------------
async def test_status_after_reboot_with_open_roof(roro):
    await apply_profile(roro, SINGLE)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0)

    await roro.wait_status("OPEN", timeout=5)


async def test_status_after_reboot_with_closed_roof(roro):
    await apply_profile(roro, SINGLE)

    await roro.restart()

    await roro.wait_status("CLOSED", timeout=5)


async def test_rain_after_reboot_closes_the_open_roof(roro):
    await apply_profile(roro, SINGLE, while_open="close")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0)
    await roro.sim_input(5, True)  # rain

    await roro.wait_status("CLOSED", timeout=30)


async def test_dual_roof_is_open_only_when_both_halves_are_open(roro):
    await apply_profile(roro, DUAL_SYNC)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0, RORO_SIM_POS_H2=0.5)  # H2 stands halfway
    await roro.settle(1.0)
    assert roro.status() == "INTERMEDIATE"

    await roro.restart(RORO_SIM_POS=1.0)  # both halves open
    await roro.wait_status("OPEN", timeout=5)


async def test_status_follows_the_limit_switch_after_a_stop(roro):
    """E-STOP at the end of the travel: the roof stands on the limit, so the status is not 'STOPPED'."""
    await apply_profile(roro, SINGLE)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.sim_input(4, True)
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)

    await roro.wait_status("OPEN", timeout=3)  # follows the limit switch after the settling time
    assert roro.alarm() == "E-STOP ACTIVE"  # the lock stays visible


# --- BUG-3: NC polarity applies to the E-STOP and the wall buttons -------------------------
async def test_nc_estop_triggers_when_the_contact_opens(roro):
    await apply_profile(roro, NCCTL)  # a healthy NC loop rests with the input active (contact closed)

    await roro.settle(0.6)
    assert roro.alarm() != "E-STOP ACTIVE"

    await roro.sim_input(4, False)  # contact opens: E-STOP pressed or wire broken
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)


async def test_nc_estop_does_not_trigger_when_the_loop_closes_again(roro):
    await apply_profile(roro, NCCTL)
    await roro.sim_input(4, False)
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)

    await roro.sim_input(4, True)  # loop closed again: no new E-STOP, the lock stays until reset
    await roro.settle(0.8)
    await roro.press("Reset E-STOP Lockout")
    await roro.wait_status("CLOSED", timeout=3)  # roof stands on the close limit

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)


async def test_nc_wall_button_acts_when_its_contact_opens(roro):
    await apply_profile(roro, NCCTL)  # NC contact closed (input active): idle

    await roro.settle(0.6)
    assert roro.all_relays_off()
    assert roro.status() == "CLOSED"

    await roro.sim_input(7, False)  # contact opens: wall button "pressed"
    await roro.wait_status("OPEN", timeout=20)


# --- BUG-4: Alarm Status has a value after a reboot ------------------------------------------
async def test_the_alarm_is_clear_after_a_reboot(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Sim Stuck", True)
    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Close Not Released!", timeout=10)

    await roro.restart()

    await roro.wait_alarm("CLEAR", timeout=5)
    assert roro.status() == "CLOSED"
