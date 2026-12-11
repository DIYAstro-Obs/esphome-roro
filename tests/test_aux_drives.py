"""Two drives per roof half (aux relays, e.g. one linear actuator per side).

The logic switches both drives of a half together; each drive has its own manual switch ("Motor Open" and
"Motor Open Aux") for adjusting it alone. Layout "auxdrives" (see wiring.py): the second drive of half 1 is on the
simulated relays 9 / 10, of half 2 on 11 / 12; the limit switches of both drives are wired, limit logic "and".
The roof model moves a half with its first drive; the second drive is only checked at the relays. The `roro` fixture
fails a test when the open and close relay of one drive were ever on at the same time.
"""
import time

import pytest

from profiles import Profile, apply_profile

pytestmark = pytest.mark.slow

AUX_SINGLE = Profile("single-auxdrives", "single", limit_logic="and", layout="auxdrives")
AUX_DUAL = Profile("dual_sync-auxdrives", "dual_sync", limit_logic="and", layout="auxdrives")


@pytest.mark.parametrize("profile", [AUX_SINGLE, AUX_DUAL], ids=lambda p: p.id)
async def test_the_second_drive_runs_with_the_first(roro, profile):
    await apply_profile(roro, profile)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    for half in range(1, profile.halves + 1):
        first = roro.first_on(f"Hardware Relay {profile.open_relay(half)}", after=t0)
        second = roro.first_on(f"Hardware Relay {profile.aux_open_relay(half)}", after=t0)
        assert first is not None and second is not None, f"half {half}"
        assert abs(second - first) < 0.5, f"half {half}: the drives started {second - first:.2f} s apart"
    await roro.settle(0.3)
    assert roro.all_relays_off()

    t1 = time.monotonic()
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    for half in range(1, profile.halves + 1):
        assert roro.first_on(f"Hardware Relay {profile.close_relay(half)}", after=t1) is not None
        assert roro.first_on(f"Hardware Relay {profile.aux_close_relay(half)}", after=t1) is not None
    await roro.settle(0.3)
    assert roro.all_relays_off()


async def test_stop_switches_off_both_drives(roro):
    profile = AUX_SINGLE
    await apply_profile(roro, profile)

    roro.cover_open()
    await roro.wait_for("switch", f"Hardware Relay {profile.aux_open_relay()}", lambda v: v is True, timeout=5)
    await roro.settle(1.0)  # off the close limit switches, so the stop leaves the roof halfway
    roro.cover_stop()
    await roro.wait_stopped()
    await roro.settle(0.3)
    assert not roro.relay(profile.open_relay())
    assert not roro.relay(profile.aux_open_relay())


async def test_each_drive_has_its_own_manual_switch(roro):
    """Adjusting: the manual switch of one drive moves only that drive."""
    profile = AUX_SINGLE
    await apply_profile(roro, profile)

    await roro.switch("Motor Open Aux", True)
    await roro.settle(0.3)
    assert roro.relay(profile.aux_open_relay())
    assert not roro.relay(profile.open_relay())
    await roro.switch("Motor Open Aux", False)
    await roro.settle(0.3)
    assert roro.all_relays_off()

    await roro.switch("Motor Close", True)
    await roro.settle(0.3)
    assert roro.relay(profile.close_relay())
    assert not roro.relay(profile.aux_close_relay())
    await roro.switch("Motor Close", False)
    await roro.settle(0.3)
    assert roro.all_relays_off()


async def test_each_manual_switch_stops_at_the_limit_switch_of_its_own_drive(roro):
    """The first drive stops at the primary switch, the second at the aux switch (the model moves the half with the
    first drive; the aux open switch reports the end at 60 % of the travel)."""
    profile = AUX_SINGLE
    await apply_profile(roro, profile)

    await roro.switch("Motor Open Aux", True)
    await roro.switch("Motor Open", True)
    await roro.wait_for("switch", "Motor Open Aux", lambda v: v is False, 6, "second drive off at the aux switch")
    assert roro.position(1) < 0.9
    assert roro.value("switch", "Motor Open") is True  # the first drive runs on to its own switch
    assert not roro.relay(profile.aux_open_relay())

    await roro.wait_for("switch", "Motor Open", lambda v: v is False, 6, "first drive off at the primary switch")
    assert roro.position(1) == pytest.approx(1.0, abs=0.05)
    assert roro.all_relays_off()


async def test_the_directions_of_the_second_drive_are_interlocked(roro):
    profile = AUX_SINGLE
    await apply_profile(roro, profile)

    await roro.switch("Motor Open Aux", True)
    await roro.settle(0.3)
    await roro.switch("Motor Close Aux", True)
    await roro.settle(0.6)
    assert roro.value("switch", "Motor Open Aux") is False
    assert roro.value("switch", "Motor Close Aux") is True
    assert not roro.relay(profile.aux_open_relay())
    assert roro.relay(profile.aux_close_relay())
    await roro.switch("Motor Close Aux", False)


async def test_the_roof_is_open_only_when_both_drives_reached_their_limit(roro):
    """Limit logic "and": the sequence ends when the limit switches of both drives report the end."""
    profile = AUX_SINGLE
    await apply_profile(roro, profile)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    assert roro.value("binary_sensor", "Limit Open") is True
    assert roro.value("binary_sensor", "Limit Open Aux") is True
