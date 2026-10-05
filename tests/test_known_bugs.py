"""Known bugs from the review of 2026-10-05, written down as tests of the DESIRED behaviour.

Each test is marked xfail(strict=True): it documents the bug today and turns red as soon as the
bug is fixed, which forces removing the marker and keeps the test as a regression guard.
"""
import pytest

from profiles import Profile, apply_profile

pytestmark = pytest.mark.slow

SINGLE = Profile("single", "single")


# --- supporting check (a regular test): the reboot tests below rely on it -----------------
async def test_configuration_survives_a_reboot(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    await roro.number("Warning Delay", 4)

    await roro.restart()

    assert roro.value("select", "Roof Mode") == "single"
    assert roro.value("select", "Limit Open (Half 1)") == "phys_input_0"
    assert roro.value("select", "Motor Close (Half 1)") == "phys_relay_1"
    assert roro.value("select", "Unsafe Condition Action") == "auto_close"
    assert roro.value("number", "Warning Delay") == pytest.approx(4.0)


# --- BUG-1: an aborted sequence leaves the status on "Pre-Check..." ------------------------
@pytest.mark.xfail(strict=True, reason="BUG-1: status stays 'Pre-Check...' after an aborted close")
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


@pytest.mark.xfail(strict=True, reason="BUG-1: status stays 'Pre-Check...' after an aborted open")
async def test_aborted_open_keeps_previous_status(roro):
    await apply_profile(roro, SINGLE, unsafe_action="prevent_open")
    await roro.sim_input(5, True)
    await roro.settle(0.6)
    roro.cover_open()
    await roro.wait_alarm("ERROR: Unsafe Condition!", timeout=5)
    await roro.settle(0.5)

    assert roro.status() == "CLOSED"


# --- BUG-2: after a reboot the status is not derived from the limit switches ---------------
# The cover logic runs before the persisted selects are restored, sets "INTERMEDIATE" and never
# corrects it, even though a limit switch is active.
@pytest.mark.xfail(strict=True, reason="BUG-2: status stays 'INTERMEDIATE' after a reboot with the roof open")
async def test_status_after_reboot_with_open_roof(roro):
    await apply_profile(roro, SINGLE)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0)

    await roro.wait_status("OPEN", timeout=5)


@pytest.mark.xfail(strict=True, reason="BUG-2: status stays 'INTERMEDIATE' after a reboot with the roof closed")
async def test_status_after_reboot_with_closed_roof(roro):
    await apply_profile(roro, SINGLE)

    await roro.restart()

    await roro.wait_status("CLOSED", timeout=5)


@pytest.mark.xfail(strict=True, reason="BUG-2: auto-close does not trigger after a reboot with the roof open")
async def test_rain_after_reboot_closes_the_open_roof(roro):
    await apply_profile(roro, SINGLE, unsafe_action="auto_close")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.restart(RORO_SIM_POS=1.0)
    await roro.sim_input(5, True)  # rain

    await roro.wait_status("CLOSED", timeout=30)


# --- BUG-3: NC polarity is ignored for E-STOP and wall buttons -----------------------------
@pytest.mark.xfail(strict=True, reason="BUG-3: E-STOP ignores the NC setting of its input")
async def test_nc_estop_triggers_when_the_contact_opens(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Input 4 - Normally Closed", True)

    await roro.sim_input(4, True)  # healthy NC loop: contact closed, input active
    await roro.settle(0.6)
    assert roro.alarm() != "E-STOP ACTIVE"

    await roro.sim_input(4, False)  # contact opens: E-STOP pressed or wire broken
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)
