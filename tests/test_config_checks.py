"""Checks of roro-config.yaml: a wrong configuration has to fail when ESPHome validates it, with a message that
names the problem (esphome-roro/config/checks.yaml), and a right one has to produce exactly the entities that are
wired. These tests only validate the configuration (`esphome config`, a few seconds each), nothing is compiled.
"""
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]


EXAMPLES = sorted((REPO / "esphome-roro/config/examples").glob("*.yaml"))


def run_config(tmp_path: pathlib.Path, overrides: dict, base: "pathlib.Path | None" = None) -> "tuple[int, str]":
    """`esphome config` of the real entry file with some keys of roro-config.yaml replaced (`base`: another
    file instead of the shipped roro-config.yaml, e.g. an example)."""
    work = tmp_path / "project"
    shutil.copytree(REPO / "esphome-roro", work / "esphome-roro", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(REPO / "ha-roro-controller.yaml", work)
    shutil.copy(REPO / "tests/ci/secrets.ci.yaml", work / "secrets.yaml")

    config = work / "esphome-roro/config/roro-config.yaml"
    if base is not None:
        shutil.copy(base, config)
    text = config.read_text(encoding="utf-8")
    for key, value in overrides.items():
        rendered = "[" + ", ".join(str(v) for v in value) + "]" if isinstance(value, list) else str(value)
        text, count = re.subn(rf"^{key}:.*$", f"{key}: {rendered}", text, flags=re.M)
        assert count == 1, f"key {key} is not in roro-config.yaml"
    config.write_text(text, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "esphome", "config", "ha-roro-controller.yaml"],
        cwd=work,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout + result.stderr


DUAL_MOTORS = {"roof_mode": "dual_sync", "relay_open_h2": 3, "relay_close_h2": 4}
DUAL = {**DUAL_MOTORS, "input_limit_open_h2": 3, "input_limit_close_h2": 4}  # limit switches on both halves
RELAY_BOARD = {"hardware": "esp32_relay_x2", "network": "wifi"}  # relays 1..2, inputs 1..4, no Ethernet, no I2C

INVALID = [
    ({"roof_mode": "triple"}, "CONFIG_ERROR_roof_mode_must_be_single_or_dual_sync_or_dual_stagger"),
    ({"drive": "magic"}, "CONFIG_ERROR_drive_must_be_relay_or_impulse"),
    ({"limit_logic_open": "xor"}, "CONFIG_ERROR_limit_logic_open_must_be_primary_or_aux_or_or_or_and"),
    ({"limit_logic_close": "xor"}, "CONFIG_ERROR_limit_logic_close_must_be_primary_or_aux_or_or_or_and"),
    ({"network": "bluetooth"}, "CONFIG_ERROR_network_must_be_ethernet_or_wifi"),
    ({"relay_open_h1": "none"}, "CONFIG_ERROR_relay_open_h1_and_relay_close_h1_must_be_set"),
    ({"relay_close_h1": "none"}, "CONFIG_ERROR_relay_open_h1_and_relay_close_h1_must_be_set"),
    ({"roof_mode": "dual_sync"}, "CONFIG_ERROR_a_dual_roof_needs_relay_open_h2_and_relay_close_h2"),
    (DUAL_MOTORS, "CONFIG_ERROR_a_dual_roof_needs_limit_switches_on_both_halves_or_on_none_for_each_direction"),
    (
        {**DUAL, "input_limit_close_h2": "none"},
        "CONFIG_ERROR_a_dual_roof_needs_limit_switches_on_both_halves_or_on_none_for_each_direction",
    ),
    (
        {"relay_open_h2": 3, "relay_close_h2": 4},
        "CONFIG_ERROR_a_single_roof_must_not_wire_half_2_set_all_h2_keys_to_none",
    ),
    ({"input_limit_open_h2": 3}, "CONFIG_ERROR_a_single_roof_must_not_wire_half_2_set_all_h2_keys_to_none"),
    # numbers are as printed on the board: KC868-A8 relays 1..8, inputs D1..D8 = 1..8
    ({"relay_siren": 9}, "CONFIG_ERROR_a_relay_number_does_not_exist_on_this_board"),
    ({"relay_siren": 0}, "CONFIG_ERROR_a_relay_number_does_not_exist_on_this_board"),
    ({"relay_aux_1": "three"}, "CONFIG_ERROR_a_relay_number_does_not_exist_on_this_board"),
    ({"input_estop": 9}, "CONFIG_ERROR_an_input_number_does_not_exist_on_this_board"),
    ({"input_estop": 0}, "CONFIG_ERROR_an_input_number_does_not_exist_on_this_board"),
    ({"relay_siren": 1}, "CONFIG_ERROR_a_relay_is_used_for_two_functions"),
    ({"relay_aux_1": 3, "relay_aux_2": 3}, "CONFIG_ERROR_a_relay_is_used_for_two_functions"),
    ({"relay_power_h1": 1}, "CONFIG_ERROR_a_relay_is_used_for_two_functions"),
    ({"input_estop": 1}, "CONFIG_ERROR_an_input_is_used_for_two_functions"),
    ({"input_unsafe_1": 5, "input_unsafe_2": 5}, "CONFIG_ERROR_an_input_is_used_for_two_functions"),
    ({"relay_close_h1": 1}, "CONFIG_ERROR_open_and_close_on_the_same_relay_needs_drive_impulse"),
    ({"nc_inputs": [6]}, "CONFIG_ERROR_nc_inputs_lists_an_input_that_is_not_wired"),
    ({"input_estop": 5, "nc_inputs": [5, 7]}, "CONFIG_ERROR_nc_inputs_lists_an_input_that_is_not_wired"),
    # the ESP32 relay board: two relays, four inputs, WiFi only, no I2C bus
    ({"hardware": "esp32_relay_x2"}, "CONFIG_ERROR_this_board_has_no_ethernet_set_network_to_wifi"),
    ({**RELAY_BOARD, "relay_siren": 3}, "CONFIG_ERROR_a_relay_number_does_not_exist_on_this_board"),
    ({**RELAY_BOARD, "input_estop": 5}, "CONFIG_ERROR_an_input_number_does_not_exist_on_this_board"),
    ({**RELAY_BOARD, "ina219": "true"}, "CONFIG_ERROR_this_board_has_no_i2c_bus_for_the_ina219_set_ina219_to_false"),
    # the KC868-A16: outputs Y01..Y16 and inputs X01..X16 = 1..16
    ({"hardware": "kincony_kc868_a16", "relay_siren": 17}, "CONFIG_ERROR_a_relay_number_does_not_exist_on_this_board"),
    ({"hardware": "kincony_kc868_a16", "input_estop": 17}, "CONFIG_ERROR_an_input_number_does_not_exist_on_this_board"),
    # a second drive per half (aux relays)
    ({"relay_open_aux_h1": 3}, "CONFIG_ERROR_relay_open_aux_and_relay_close_aux_must_both_be_set_or_both_none"),
    ({"relay_close_aux_h1": 4, "limit_logic_open": "and", "limit_logic_close": "and"}, "CONFIG_ERROR_relay_open_aux_and_relay_close_aux_must_both_be_set_or_both_none"),
    ({"relay_open_aux_h1": 3, "relay_close_aux_h1": 4}, "CONFIG_ERROR_aux_relays_need_limit_logic_and"),
    (
        {"relay_open_aux_h1": 3, "relay_close_aux_h1": 4, "limit_logic_open": "and"},
        "CONFIG_ERROR_aux_relays_need_limit_logic_and",
    ),
    (
        {"relay_open_aux_h1": 3, "relay_close_aux_h1": 3, "limit_logic_open": "and", "limit_logic_close": "and"},
        "CONFIG_ERROR_open_and_close_on_the_same_relay_needs_drive_impulse",
    ),
    ({"relay_open_aux_h1": 1, "relay_close_aux_h1": 4, "limit_logic_open": "and", "limit_logic_close": "and"}, "CONFIG_ERROR_a_relay_is_used_for_two_functions"),
    (
        {"relay_open_aux_h2": 3, "relay_close_aux_h2": 4, "limit_logic_open": "and", "limit_logic_close": "and"},
        "CONFIG_ERROR_a_single_roof_must_not_wire_half_2_set_all_h2_keys_to_none",
    ),
]


@pytest.mark.parametrize("overrides, error", INVALID, ids=lambda v: v if isinstance(v, str) else None)
def test_a_wrong_configuration_fails_with_a_message_that_names_the_problem(tmp_path, overrides, error):
    code, output = run_config(tmp_path, overrides)
    assert code != 0, "the configuration was accepted"
    assert error in output, output[:1500]


VALID = [
    pytest.param({}, id="default"),
    pytest.param(RELAY_BOARD, id="ESP32 relay board"),
    pytest.param(
        {**RELAY_BOARD, "input_unsafe_1": 3, "input_unsafe_2": 4, "nc_inputs": [3]}, id="ESP32 relay board, unsafe inputs"
    ),
    pytest.param({"drive": "impulse", "relay_close_h1": 1}, id="toggle drive"),
    pytest.param(
        {**DUAL, "drive": "impulse", "relay_close_h1": 1, "relay_open_h2": 3, "relay_close_h2": 3}, id="toggle drive, two halves"
    ),
    pytest.param({**DUAL, "relay_power_h1": 5, "relay_power_h2": 5}, id="one power relay for both halves"),
    pytest.param({"relay_aux_8": 8, "input_estop": 8}, id="the highest numbers of the board"),
    pytest.param({"hardware": "kincony_kc868_a16", "relay_siren": 16, "input_estop": 16}, id="KC868-A16, the highest numbers"),
    pytest.param(
        {"relay_open_aux_h1": 3, "relay_close_aux_h1": 4, "input_limit_open_aux_h1": 3, "input_limit_close_aux_h1": 4, "limit_logic_open": "and", "limit_logic_close": "and"},
        id="two drives per half",
    ),
    pytest.param(
        {"limit_logic_open": "primary", "relay_open_aux_h1": 3, "relay_close_aux_h1": 4,
          "input_limit_open_h1": "none", "input_limit_close_h1": "none"},
        id="two drives per half without limit switches (the travel time ends the movement)",
    ),
    pytest.param(
        {"input_estop": 5, "input_unsafe_1": 6, "input_mount_parked": 7, "nc_inputs": [5, 7]}, id="NC inputs that are wired"
    ),
    pytest.param(
        {
            "relay_aux_8": 8,
            "input_limit_open_aux_h1": 5,
            "input_limit_close_aux_h1": 6,
            "limit_logic_open": "and",
            "limit_logic_close": "or",
        },
        id="aux limit switches and logic",
    ),
]


@pytest.mark.parametrize("overrides", VALID)
def test_a_right_configuration_is_accepted(tmp_path, overrides):
    code, output = run_config(tmp_path, overrides)
    assert code == 0, output[:1500]
    assert "Configuration is valid" in output


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.stem)
def test_the_examples_are_valid(tmp_path, example):
    code, output = run_config(tmp_path, {}, base=example)
    assert code == 0, output[:1500]
    assert "Configuration is valid" in output


def has_entity(output: str, name: str) -> bool:
    """The resolved configuration lists an entity with exactly this name (a name with a colon is quoted)."""
    return any(f"name: {quote}{name}{quote}\n" in output for quote in ("", "'", '"'))


def test_a_function_that_is_not_wired_has_no_entity(tmp_path):
    code, output = run_config(tmp_path, {})
    assert code == 0, output[:1500]
    assert has_entity(output, "Limit Open")  # wired in the shipped configuration (one half: no "(Half 1)" suffix)
    assert has_entity(output, "Motor Open")
    for name in (
        "Motor Open (Half 1)",
        "Limit Open Aux",
        "Motor Open Aux",
        "Motor Close Aux",
        "Motor Open (Half 2)",
        "Unsafe Input 1",
        "Unsafe 1 Arm Delay",
        "Unsafe Inputs Override",
        "Unsafe Override Duration",
        "Unsafe Override Remaining",
        "Auxiliary Switch 1",
        "Aux Switch 1 - Start ON",
        "Mount Parked",
        "E-Stop",
    ):
        assert not has_entity(output, name), name


def test_a_wired_function_has_its_entities(tmp_path):
    code, output = run_config(
        tmp_path,
        {
            **DUAL,
            "relay_aux_1": 8,
            "input_estop": 5,
            "input_unsafe_1": 6,
            "input_unsafe_3": 7,
            "input_mount_parked": 8,
            # no close switches (frees input 4): both halves alike
            "input_limit_close_h1": "none",
            "input_limit_close_h2": "none",
            "input_limit_open_aux_h1": 4,
        },
    )
    assert code == 0, output[:1500]
    for name in (
        "Motor Open (Half 2)",
        "Auxiliary Switch 1",
        "Aux Switch 1 - Start ON",
        "E-Stop",
        "Unsafe Input 1",
        "Unsafe 1 Arm Delay",
        "Unsafe 1 Cooldown",
        "Unsafe Input 3",
        "Unsafe Inputs Override",
        "Unsafe Override Remaining",
        "Mount Parked",
        "Limit Open Aux (Half 1)",
    ):
        assert has_entity(output, name), name
    for name in ("Auxiliary Switch 2", "Unsafe Input 2", "Unsafe 2 Arm Delay", "Unsafe Input 4"):
        assert not has_entity(output, name), name
    assert has_entity(output, "Motor Open (Half 1)")  # two halves: the suffix tells them apart
    assert not has_entity(output, "Motor Open")


def test_a_second_drive_per_half_has_its_own_manual_switches(tmp_path):
    code, output = run_config(
        tmp_path,
        {**DUAL, "relay_open_aux_h1": 5, "relay_close_aux_h1": 6, "relay_open_aux_h2": 7, "relay_close_aux_h2": 8, "limit_logic_open": "and", "limit_logic_close": "and"},
    )
    assert code == 0, output[:1500]
    for name in (
        "Motor Open (Half 1)",
        "Motor Open Aux (Half 1)",
        "Motor Close Aux (Half 1)",
        "Motor Open Aux (Half 2)",
        "Motor Close Aux (Half 2)",
    ):
        assert has_entity(output, name), name


def test_the_esp32_relay_board_example_has_the_entities_of_the_first_throw(tmp_path):
    example = REPO / "esphome-roro/config/examples/esp32-relay-x2_minimal.yaml"
    code, output = run_config(tmp_path, {}, base=example)
    assert code == 0, output[:1500]
    for name in (
        "Motor Open",
        "Motor Close",
        "Limit Open",
        "Limit Close",
        "Unsafe Input 1",
        "Unsafe Input 2",
        "Unsafe Before Opening",
        "Unsafe While Opening",
        "Unsafe While Open",
    ):
        assert has_entity(output, name), name
    for name in ("Motor Open (Half 2)", "Unsafe Input 3", "E-Stop", "Mount Parked", "Auxiliary Switch 1", "Limit Open Aux"):
        assert not has_entity(output, name), name


OPERATING_VALUES = [
    "Warning Delay",
    "Reboot Without Home Assistant",
    "Travel Time Open (Half 1)",
    "Travel Time Close (Half 1)",
    "Travel Time Open (Half 2)",
    "Travel Time Close (Half 2)",
    "Stagger Delay (2nd Half)",
    "Impulse Duration (Half 1)",
    "Impulse Duration (Half 2)",
    "Power Relay Delay",
    "Limit Release Time",
    "Enable Warning Siren",
    "Require Mount Parked",
    "Require Mount Parked for Auto-Close",
    "Unsafe Before Opening",
    "Unsafe While Opening",
    "Unsafe While Open",
    "Unsafe Override Duration",
]
# the same values of a roof with one half: no suffix, no second half
OPERATING_VALUES_SINGLE = [name.replace(" (Half 1)", "") for name in OPERATING_VALUES if "(Half 2)" not in name]


def test_an_installation_only_has_the_operating_values_it_needs(tmp_path):
    """One half, impulse drive, limit switches, no siren, no power relay, no mount input, no unsafe input."""
    example = REPO / "esphome-roro/config/examples/esp32-relay-x2_impulse.yaml"
    code, output = run_config(tmp_path, {}, base=example)
    assert code == 0, output[:1500]
    present = {name for name in OPERATING_VALUES_SINGLE if has_entity(output, name)}
    assert present == {
        "Warning Delay",
        "Reboot Without Home Assistant",
        "Travel Time Open",
        "Travel Time Close",
        "Impulse Duration",
        "Limit Release Time",
    }
    assert not has_entity(output, "Reset E-STOP Lockout")  # no E-STOP input: nothing can lock the controller


def test_a_relay_drive_has_no_impulse_duration_and_a_single_roof_no_second_half_values(tmp_path):
    code, output = run_config(tmp_path, {})
    assert code == 0, output[:1500]
    for name in ("Impulse Duration", "Impulse Duration (Half 2)", "Travel Time Open (Half 2)", "Stagger Delay (2nd Half)"):
        assert not has_entity(output, name), name
    # the shipped configuration wires only the two motors and two limit switches
    assert has_entity(output, "Warning Delay")
    assert has_entity(output, "Travel Time Open")


@pytest.mark.parametrize("network", ["ethernet", "wifi"])
def test_the_reboot_timers_of_esphome_are_off(tmp_path, network):
    """ESPHome reboots after 15 minutes without an API client or without WiFi by default, also while the roof moves;
    the controller has its own check instead (core/reboot_without_ha.yaml)."""
    code, output = run_config(tmp_path, {"network": network})
    assert code == 0, output[:1500]
    for component in ["api"] + (["wifi"] if network == "wifi" else []):
        block = re.search(rf"^{component}:\n((?:[ ]+.*\n)+)", output, re.M)
        assert block and re.search(r"^  reboot_timeout: 0s$", block.group(1), re.M), component
    assert re.findall(r"^ *reboot_timeout: (?!0s$).*$", output, re.M) == []
    assert re.search(r"^api:\n(?:[ ]+.*\n)*  encryption:", output, re.M)  # merged with the block of the entry file


def test_a_sensor_without_an_update_interval_is_updated_by_something(tmp_path):
    """`update_interval: never` alone leaves a sensor without a value for good ("unknown" in Home Assistant):
    an action or a lambda has to update or publish it."""
    code, output = run_config(tmp_path, {"input_unsafe_1": 3})
    assert code == 0, output[:1500]
    items = re.split(r"^  - (?=platform: )", output, flags=re.M)
    never = [item for item in items if re.search(r"^    update_interval: (never|4294967295ms)$", item, re.M)]
    ids = {re.search(r"^    id: (\w+)$", item, re.M).group(1) for item in never}
    assert {"sensor_reset_reason", "unsafe_override_remaining"} <= ids
    for sensor in ids:
        updated = re.search(rf"component\.update:\s+id: {sensor}\b", output)
        published = re.search(rf"id\({sensor}\)\.publish_state\(", output)
        assert updated or published, f"nothing gives {sensor} a value"


def test_the_override_buttons_only_exist_without_a_limit_switch_for_their_direction(tmp_path):
    """With a limit switch the status follows it; a mark would only be replaced by INTERMEDIATE at once."""
    code, output = run_config(tmp_path, {})
    assert code == 0, output[:1500]
    assert not has_entity(output, "Override: Mark Roof as OPEN")
    assert not has_entity(output, "Override: Mark Roof as CLOSED")

    code, output = run_config(tmp_path / "open", {"input_limit_open_h1": "none"})
    assert code == 0, output[:1500]
    assert has_entity(output, "Override: Mark Roof as OPEN")
    assert not has_entity(output, "Override: Mark Roof as CLOSED")


def test_without_limit_switches_there_is_no_limit_release_time(tmp_path):
    code, output = run_config(tmp_path, {"input_limit_open_h1": "none", "input_limit_close_h1": "none"})
    assert code == 0, output[:1500]
    assert not has_entity(output, "Limit Release Time")


def test_a_fully_wired_installation_has_every_operating_value(tmp_path):
    code, output = run_config(
        tmp_path,
        {
            "roof_mode": "dual_stagger",
            "drive": "impulse",
            "relay_open_h2": 3,
            "relay_close_h2": 4,
            "input_limit_open_h2": 3,
            "input_limit_close_h2": 4,
            "relay_power_h1": 5,
            "relay_siren": 7,
            "input_mount_parked": 7,
            "input_unsafe_1": 6,
            "input_estop": 5,
        },
    )
    assert code == 0, output[:1500]
    for name in OPERATING_VALUES:
        assert has_entity(output, name), name
    assert has_entity(output, "Reset E-STOP Lockout")
