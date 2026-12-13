"""The first-throw installation (layout "lite"): one roof half, relay drive, primary limit switches and the
unsafe inputs 1 and 2, nothing else (no E-STOP, siren, power relay, mount parked, wall buttons, aux switches).

These tests also make up the quick run (scripts/check.ps1 -Quick) together with everything that runs on the
default installation.
"""
import pytest

import wiring
from profiles import LITE, apply_profile

pytestmark = pytest.mark.slow

UNSAFE = wiring.LITE_UNSAFE  # (1, 2)


async def test_open_and_close(roro):
    await apply_profile(roro, LITE)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(1.0, abs=0.02)
    assert roro.all_relays_off()

    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)
    assert roro.all_relays_off()


async def test_a_new_device_does_nothing_on_unsafe_until_it_is_set(roro):
    await roro.use(LITE)  # a different build: a fresh device without stored settings
    assert roro.value("select", "Unsafe Before Opening") == "allow"
    assert roro.value("select", "Unsafe While Opening") == "continue"
    assert roro.value("select", "Unsafe While Open") == "nothing"


@pytest.mark.parametrize("n", UNSAFE)
async def test_an_unsafe_input_prevents_opening(roro, n):
    await apply_profile(roro, LITE, before_opening="prevent")

    await roro.sim_input(wiring.UNSAFE_INPUT[n], True)
    await roro.wait_for("binary_sensor", f"Unsafe Input {n}", lambda v: v is True, 3, "armed")  # arm delay 0
    roro.cover_open()
    await roro.wait_alarm("ERROR: Unsafe Condition!", timeout=5)
    await roro.settle(1.0)
    assert roro.all_relays_off()
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)


@pytest.mark.parametrize("n", UNSAFE)
async def test_an_unsafe_input_closes_an_open_roof(roro, n):
    await apply_profile(roro, LITE, while_open="close")

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.sim_input(wiring.UNSAFE_INPUT[n], True)  # the watchdog checks every 5 s
    await roro.wait_status("CLOSED", timeout=30)
    await roro.settle(0.3)
    assert roro.position(1) == pytest.approx(0.0, abs=0.02)


async def test_an_unsafe_input_changes_nothing_while_the_action_is_none(roro):
    await apply_profile(roro, LITE)

    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)

    await roro.sim_input(wiring.UNSAFE_INPUT[1], True)
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")
    await roro.settle(8.0)  # more than one watchdog interval
    assert roro.status() == "OPEN"
