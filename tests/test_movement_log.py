"""The log lines of a movement: every one says when it starts, when it ends and why (log level INFO).

The lines are read from the output of the simulated controller. Each test compares all lines of the roof logic (without
those of the power relay and the siren), so a missing, doubled or misplaced line fails too.
"""
import re

import pytest

import wiring
from profiles import NOLIMITS, SINGLE, Profile, apply_profile

pytestmark = pytest.mark.slow

SECONDS = r"(\d+\.\d) s"


def check(lines: list, expected: list) -> list:
    """All lines match the expected patterns in this order; returns the seconds they contain."""
    lines = [line for line in lines if not re.match(r"I (Power Relay|Siren) ", line)]
    assert len(lines) == len(expected), "\n".join(lines)
    seconds = []
    for line, pattern in zip(lines, expected):
        match = re.fullmatch(pattern, line)
        assert match, f"{line!r} does not match {pattern!r}; all lines:\n" + "\n".join(lines)
        seconds += [float(s) for s in match.groups()]
    return seconds


async def test_a_movement_logs_its_start_and_its_end(roro):
    await apply_profile(roro, SINGLE)
    for command, name, status, relay in (
        (roro.cover_open, "Opening", "OPEN", SINGLE.open_relay()),
        (roro.cover_close, "Closing", "CLOSED", SINGLE.close_relay()),
    ):
        mark = roro.log_mark()
        command()
        await roro.wait_status(status, timeout=20)
        await roro.settle(0.5)

        verb = "open" if name == "Opening" else "close"
        seconds = check(
            roro.logic_log(mark),
            [f"I Cover command: {verb}", f"I {name} started", f"I {name} finished after {SECONDS}: limit reached"],
        )
        on, off = roro.pulses(f"Hardware Relay {relay}")[-1]
        assert seconds[0] == pytest.approx(off - on, abs=0.4)  # the time the motor ran


async def test_without_limit_switches_the_travel_time_is_the_reason(roro):
    await apply_profile(roro, NOLIMITS)
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.5)

    seconds = check(
        roro.logic_log(mark),
        ["I Cover command: open", "I Opening started", rf"I Opening finished after {SECONDS}: travel time over \(no limit switch\)"],
    )
    assert seconds[0] == pytest.approx(5.0, abs=0.4)


async def test_a_stop_is_logged_with_its_reason(roro):
    await apply_profile(roro, SINGLE)
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_status("Opening...", timeout=5)
    await roro.settle(1.0)
    roro.cover_stop()
    await roro.wait_stopped()
    await roro.settle(0.5)

    seconds = check(
        roro.logic_log(mark),
        ["I Cover command: open", "I Opening started", "I Cover command: stop", f"I Opening stopped after {SECONDS}"],
    )
    assert seconds[0] == pytest.approx(1.0, abs=0.4)


async def test_the_estop_is_the_reason_of_the_stop_and_of_the_refusal(roro):
    await apply_profile(roro, SINGLE)
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_status("Opening...", timeout=5)
    await roro.settle(1.0)
    await roro.sim_input(wiring.ESTOP_INPUT, True)
    await roro.wait_alarm("E-STOP ACTIVE", timeout=3)
    roro.cover_close()
    await roro.settle(1.0)

    check(
        roro.logic_log(mark),
        [
            "I Cover command: open",
            "I Opening started",
            "W E-STOP triggered",
            f"I Opening stopped after {SECONDS}",
            "I Cover command: close",
            "W Closing refused: the E-STOP lock is active",
        ],
    )
    assert roro.all_relays_off()


@pytest.mark.parametrize("drive", ["relay", "pair"])
async def test_a_reversal_ends_one_movement_and_starts_the_other(roro, drive):
    await apply_profile(roro, Profile(f"single-{drive}", "single", drive))
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_status("Opening...", timeout=5)
    await roro.settle(1.5)
    roro.cover_close()
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.5)

    check(
        roro.logic_log(mark),
        [
            "I Cover command: open",
            "I Opening started",
            "I Cover command: close",
            f"I Opening stopped after {SECONDS}: the roof reverses",
            "I Closing started",
            f"I Closing finished after {SECONDS}: limit reached",
        ],
    )


async def test_an_automatic_close_names_the_unsafe_condition(roro):
    await apply_profile(roro, SINGLE, while_open="close")
    roro.cover_open()
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.5)
    mark = roro.log_mark()
    await roro.sim_input(wiring.UNSAFE_INPUT[1], True)
    await roro.wait_status("CLOSED", timeout=20)
    await roro.settle(0.5)

    check(
        roro.logic_log(mark),
        [
            "W Unsafe condition while the roof is not closed: closing it",
            r"I Closing started \(automatic close: unsafe condition\)",
            f"I Closing finished after {SECONDS}: limit reached",
        ],
    )


async def test_a_jammed_roof_logs_that_the_limit_was_not_reached(roro):
    await apply_profile(roro, SINGLE)
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_status("Opening...", timeout=5)
    await roro.settle(1.5)  # past the close aux switch: the release check is done
    await roro.switch("Sim Stuck", True)
    await roro.wait_alarm("ERROR: Limit Not Reached!", timeout=15)
    await roro.settle(0.5)

    seconds = check(
        roro.logic_log(mark),
        [
            "I Cover command: open",
            "I Opening started",
            f"W Opening stopped after {SECONDS}: limit not reached within the travel time",
        ],
    )
    assert seconds[0] == pytest.approx(5.0, abs=0.4)


async def test_a_limit_switch_that_does_not_release_is_the_reason_of_the_stop(roro):
    await apply_profile(roro, SINGLE)
    await roro.switch("Sim Stuck", True)
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_alarm("ERROR: Limit Close Not Released!", timeout=10)
    await roro.settle(0.5)

    check(
        roro.logic_log(mark),
        [
            "I Cover command: open",
            "I Opening started",
            "W Limit Close did not release: stopping",
            f"I Opening stopped after {SECONDS}",
        ],
    )


async def test_a_stop_during_the_warning_time_never_logs_a_start(roro):
    await apply_profile(roro, SINGLE)
    await roro.number("Warning Delay", 5)
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_status("Warning...", timeout=5)
    roro.cover_stop()
    await roro.settle(1.0)

    check(
        roro.logic_log(mark),
        ["I Cover command: open", "I Cover command: stop", "I Opening cancelled before the motors started"],
    )


async def test_a_command_without_a_movement_logs_why(roro):
    await apply_profile(roro, SINGLE, before_opening="prevent")

    mark = roro.log_mark()
    roro.cover_close()  # the roof is closed
    await roro.settle(0.5)
    check(roro.logic_log(mark), ["I Cover command: close", "I Closing not needed: the roof is already CLOSED"])

    await roro.sim_input(wiring.UNSAFE_INPUT[1], True)
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is True, 3, "armed")
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_alarm("ERROR: Unsafe Condition!", timeout=5)
    await roro.settle(0.5)
    check(roro.logic_log(mark), ["I Cover command: open", "W Opening refused: an unsafe input is armed"])

    await roro.sim_input(wiring.UNSAFE_INPUT[1], False)
    await roro.wait_for("binary_sensor", "Unsafe Input 1", lambda v: v is False, 3, "clear")
    mark = roro.log_mark()
    roro.cover_open()
    await roro.wait_status("Opening...", timeout=5)
    roro.cover_open()  # it is already opening
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.5)
    check(
        roro.logic_log(mark),
        [
            "I Cover command: open",
            "I Opening started",
            "I Cover command: open",
            "I Opening already runs: request ignored",
            f"I Opening finished after {SECONDS}: limit reached",
        ],
    )

    await roro.switch("Require Mount Parked", True)
    await roro.sim_input(wiring.MOUNT_INPUT, False)
    mark = roro.log_mark()
    roro.cover_close()
    await roro.wait_alarm("ERROR: Mount Not Parked!", timeout=5)
    await roro.settle(0.5)
    check(roro.logic_log(mark), ["I Cover command: close", "W Closing refused: the mount is not parked"])


async def test_a_wall_button_and_a_manual_motor_switch_are_named(roro):
    await apply_profile(roro, SINGLE)
    mark = roro.log_mark()
    await roro.sim_input(wiring.WALL_OPEN_INPUT, True)
    await roro.sim_input(wiring.WALL_OPEN_INPUT, False)
    await roro.wait_status("OPEN", timeout=20)
    await roro.settle(0.5)
    check(
        roro.logic_log(mark),
        ["I Wall button OPEN pressed", "I Opening started", f"I Opening finished after {SECONDS}: limit reached"],
    )

    mark = roro.log_mark()
    await roro.switch("Motor Close", True)
    await roro.settle(1.0)
    await roro.switch("Motor Close", False)
    await roro.settle(0.5)
    lines = [line for line in roro.logic_log(mark) if "Motor" in line]
    check(lines, ["I Motor Close: switched on by hand", "I Motor Close: switched off by hand"])
