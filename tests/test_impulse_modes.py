"""Impulse drives (garage door style): dual_impulse = two relays (open / close pulse), single_impulse =
one relay that toggles. The firmware itself does not tell the two apart: both use the impulse
scripts, and single_impulse only means that the user maps open and close to the same relay.

The simulated drive keeps running after a pulse until it reaches a limit or gets another pulse
(see tests/sim/build_sim.py). Open/close and the start timing for all drives are in test_roof_motion.py.
"""
import time

import pytest

from profiles import Profile, apply_profile

pytestmark = pytest.mark.slow

IMPULSE_DRIVES = ["dual_impulse", "single_impulse"]
SINGLE_IMPULSE = Profile("single-single_impulse", "single", "single_impulse")
DUAL_IMPULSE = Profile("single-dual_impulse", "single", "dual_impulse")


def all_relays_off(r) -> bool:
    return not any(r.relay(n) for n in range(8))


def single(drive: str) -> Profile:
    return Profile(f"single-{drive}", "single", drive)


@pytest.mark.parametrize("drive", IMPULSE_DRIVES)
async def test_impulse_length_follows_the_setting(roro, drive):
    profile = single(drive)
    await apply_profile(roro, profile)
    await roro.number("Impulse Duration (Half 1)", 600)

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
    profile = Profile("dual_sync-single_impulse", "dual_sync", "single_impulse")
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
    await apply_profile(roro, DUAL_IMPULSE)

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
    await roro.settle(0.8)
    await roro.switch("Sim Stuck", True)  # the roof jams halfway

    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    await roro.wait_for(
        "text_sensor", "Observatory Status", lambda v: v in ("STOPPED", "INTERMEDIATE"), 5, "stopped"
    )
    assert all_relays_off(roro)


@pytest.mark.parametrize(
    "drive",
    [
        "dual_relay",
        "dual_impulse",
        pytest.param(
            "single_impulse",
            marks=pytest.mark.xfail(
                strict=True,
                reason="FINDING: a toggle drive stops on the pulse of the close sequence instead of "
                "reversing, so the close sequence times out with 'Limit Not Reached'",
            ),
        ),
    ],
)
async def test_closing_while_the_roof_is_opening_reverses_it(roro, drive):
    profile = single(drive)
    await apply_profile(roro, profile)

    roro.cover_open()
    await roro.wait_for("switch", f"Hardware Relay {profile.open_relay(1)}", lambda v: v is True, 10, "open started")
    await roro.settle(1.0)  # the roof is now halfway
    assert 0.0 < roro.position(1) < 1.0

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=25)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)


@pytest.mark.parametrize(
    "drive",
    [
        pytest.param(
            drive,
            marks=pytest.mark.xfail(
                strict=True,
                reason="FINDING: stop_all_motors only switches relays off. An impulse drive keeps "
                "running after a pulse, so E-STOP and Stop do not halt the roof",
            ),
        )
        for drive in IMPULSE_DRIVES
    ],
)
@pytest.mark.parametrize("how", ["estop", "cover_stop"])
async def test_stop_halts_an_impulse_drive(roro, drive, how):
    profile = single(drive)
    await apply_profile(roro, profile)

    roro.cover_open()
    await roro.wait_for("switch", f"Hardware Relay {profile.open_relay(1)}", lambda v: v is True, 10, "open started")
    await roro.settle(1.0)
    if how == "estop":
        await roro.sim_input(4, True)
    else:
        roro.cover_stop()
    await roro.settle(0.5)
    stopped_at = roro.position(1)

    await roro.settle(3.0)  # a stopped roof does not move on
    assert roro.position(1) == pytest.approx(stopped_at, abs=0.02)
    assert roro.position(1) < 0.99
