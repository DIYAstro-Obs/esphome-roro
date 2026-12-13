"""Impulse drives (garage door style): pair = two relays (open / close pulse), toggle =
one relay that toggles. The firmware itself does not tell the two apart: both are `drive: impulse`,
and toggle only means that open and close are wired to the same relay in roro-config.yaml.

The simulated drive keeps running after a pulse until it reaches a limit or gets another pulse
(see tests/sim/build_sim.py). Open/close and the start timing for all drives are in test_roof_motion.py.
"""
import time

import pytest

import wiring
from profiles import Profile, apply_profile

pytestmark = pytest.mark.slow

IMPULSE_DRIVES = ["pair", "toggle"]
PAIR = Profile("single-pair", "single", "pair")


def single(drive: str) -> Profile:
    return Profile(f"single-{drive}", "single", drive)


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
async def test_impulse_length_follows_the_setting(roro, drive):
    profile = single(drive)
    await apply_profile(roro, profile)
    await roro.number("Impulse Duration", 600)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    pulses = roro.pulses(f"Hardware Relay {profile.open_relay(1)}", after=t0)
    assert len(pulses) == 1, pulses  # one pulse starts the roof
    on, off = pulses[0]
    assert off is not None and off - on == pytest.approx(0.6, abs=0.25)


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
async def test_power_relay_comes_first_and_goes_after_the_pulse(roro, drive):
    profile = single(drive)
    await apply_profile(roro, profile)
    await roro.number("Power Relay Delay", 1)

    t0 = time.monotonic()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=25)

    power = roro.pulses("Hardware Relay 4", after=t0)
    pulse = roro.pulses(f"Hardware Relay {profile.open_relay(1)}", after=t0)
    assert len(power) == 1 and len(pulse) == 1, (power, pulse)
    (p_on, p_off), (m_on, m_off) = power[0], pulse[0]
    assert m_on - p_on == pytest.approx(1.0, abs=0.4)  # the motor pulse waits for the power relay delay
    assert p_off is not None and m_off is not None
    assert p_off >= m_off  # the power relay stays on until the pulse is over


async def test_toggle_drive_uses_one_relay_per_half(roro):
    profile = Profile("dual_sync-toggle", "dual_sync", "toggle")
    await apply_profile(roro, profile)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)

    assert len(roro.pulses("Hardware Relay 0")) == 2  # open, close
    assert len(roro.pulses("Hardware Relay 2")) == 2
    assert roro.pulses("Hardware Relay 1") == []  # the second relay of a pair is never used
    assert roro.pulses("Hardware Relay 3") == []


async def test_pulse_pair_uses_one_relay_per_direction(roro):
    await apply_profile(roro, PAIR)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    assert len(roro.pulses("Hardware Relay 0")) == 1
    assert roro.pulses("Hardware Relay 1") == []

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    assert len(roro.pulses("Hardware Relay 0")) == 1
    assert len(roro.pulses("Hardware Relay 1")) == 1


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
async def test_jammed_impulse_roof_is_reported(roro, drive):
    await apply_profile(roro, single(drive))

    roro.cover_open()
    await roro.wait_for("switch", "Hardware Relay 0", lambda v: v is True, 10, "impulse sent")
    await roro.settle(1.5)  # past the close aux switch (40 %): the release check is done
    await roro.switch("Sim Stuck", True)  # the roof jams halfway

    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    await roro.wait_for(
        "text_sensor", "Observatory Status", lambda v: v in ("STOPPED", "INTERMEDIATE"), 5, "stopped"
    )
    assert roro.all_relays_off()


async def start_opening(roro, profile, settle=1.0):
    roro.cover_open()
    await roro.wait_for(
        "switch", f"Hardware Relay {profile.open_relay(1)}", lambda v: v is True, 10, "open pulse sent"
    )
    await roro.settle(settle)  # the roof is now on its way


@pytest.mark.parametrize("drive", ["relay", "pair", "toggle"])
async def test_closing_while_the_roof_is_opening_reverses_it(roro, drive):
    """Impulse drives are stopped first (pulse), then the close sequence starts the other way:
    a toggle drive would only stop on the start pulse, a pair drive would run on during the warning time."""
    profile = single(drive)
    await apply_profile(roro, profile)
    await start_opening(roro, profile)
    assert 0.0 < roro.position(1) < 1.0
    t0 = time.monotonic()

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=25)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert roro.all_relays_off()

    if profile.impulse:
        # after the close request: one stop pulse (relay of the running direction) and one start
        # pulse (close); a toggle drive uses the same relay for both
        relays = {profile.open_relay(1), profile.close_relay(1)}
        assert sum(len(roro.pulses(f"Hardware Relay {n}", after=t0)) for n in relays) == 2


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
async def test_an_input_that_arms_while_opening_reverses_an_impulse_drive(roro, drive):
    """"Unsafe While Opening: close" reverses like a close request: one stop pulse, one start pulse."""
    profile = single(drive)
    await apply_profile(roro, profile, while_opening="close")
    await start_opening(roro, profile)
    t0 = time.monotonic()

    await roro.sim_input(wiring.RAIN_INPUT, True)
    await roro.wait_status("CLOSED", timeout=25)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert roro.all_relays_off()
    relays = {profile.open_relay(1), profile.close_relay(1)}
    assert sum(len(roro.pulses(f"Hardware Relay {n}", after=t0)) for n in relays) == 2


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
@pytest.mark.parametrize("how", ["estop", "cover_stop"])
async def test_stop_halts_an_impulse_drive(roro, drive, how):
    profile = single(drive)
    await apply_profile(roro, profile)
    await start_opening(roro, profile)
    t0 = time.monotonic()

    if how == "estop":
        await roro.sim_input(4, True)
    else:
        roro.cover_stop()
    await roro.settle(1.5)
    stopped_at = roro.position(1)

    await roro.settle(3.0)  # a stopped roof does not move on
    assert roro.position(1) == pytest.approx(stopped_at, abs=0.02)
    assert 0.0 < roro.position(1) < 0.99
    assert roro.all_relays_off()
    # the stop is one pulse on the relay of the running direction (open relay), power relay around it
    assert len(roro.pulses(f"Hardware Relay {profile.open_relay(1)}", after=t0)) == 1
    assert len(roro.pulses("Hardware Relay 4", after=t0)) == 1


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
@pytest.mark.parametrize("how", ["estop", "cover_stop"])
async def test_stop_pulse_is_not_sent_when_the_roof_is_at_its_limit(roro, drive, how):
    """A toggle drive would start again on a pulse, so nothing is sent once the drive stopped by itself."""
    profile = single(drive)
    await apply_profile(roro, profile)
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    t0 = time.monotonic()

    if how == "estop":
        await roro.sim_input(4, True)
    else:
        roro.cover_stop()
    await roro.settle(2.5)

    assert roro.position(1) == pytest.approx(1.0, abs=0.02)
    assert roro.pulses(f"Hardware Relay {profile.open_relay(1)}", after=t0) == []
    assert roro.pulses(f"Hardware Relay {profile.close_relay(1)}", after=t0) == []
    assert roro.pulses("Hardware Relay 4", after=t0) == []


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
async def test_stop_pulse_is_not_sent_for_an_idle_roof(roro, drive):
    profile = single(drive)
    await apply_profile(roro, profile)  # closed and idle
    t0 = time.monotonic()

    roro.cover_stop()
    await roro.settle(2.0)

    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert not roro.pulses("Hardware Relay 0", after=t0)
    assert not roro.pulses("Hardware Relay 1", after=t0)


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
async def test_stop_during_the_stagger_delay_only_stops_the_running_half(roro, drive):
    """The second half has not been started yet: a stop pulse would start it."""
    profile = Profile(f"dual_stagger-{drive}", "dual_stagger", drive)
    await apply_profile(roro, profile)
    await roro.number("Stagger Delay (2nd Half)", 5)
    await start_opening(roro, profile, settle=1.0)  # half 1 runs, half 2 waits for the stagger delay
    t0 = time.monotonic()

    roro.cover_stop()
    await roro.settle(4.0)

    assert roro.position(2) == pytest.approx(0.0, abs=0.02)  # half 2 never started
    assert roro.pulses(f"Hardware Relay {profile.open_relay(2)}") == []
    assert len(roro.pulses(f"Hardware Relay {profile.open_relay(1)}", after=t0)) == 1  # half 1 stopped
    stopped_at = roro.position(1)
    assert 0.0 < stopped_at < 0.99
    await roro.settle(2.0)
    assert roro.position(1) == pytest.approx(stopped_at, abs=0.02)


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
async def test_a_travel_time_timeout_does_not_pulse_again(roro, drive):
    """After a jam the controller gives up without a stop pulse: a toggle drive would start again."""
    profile = single(drive)
    await apply_profile(roro, profile)
    await start_opening(roro, profile, settle=1.5)  # past the close aux switch: the release check is done
    await roro.switch("Sim Stuck", True)
    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    t0 = time.monotonic()

    await roro.settle(2.0)

    assert roro.pulses(f"Hardware Relay {profile.open_relay(1)}", after=t0) == []
