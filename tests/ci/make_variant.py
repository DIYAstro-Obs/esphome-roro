"""Create a build variant of the entry file next to it (CI and local checks).

Usage: python tests/ci/make_variant.py ethernet|wifi
Writes ci-<variant>.yaml into the repository root (the includes are relative to it).
"""
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]

ETHERNET = "  network: !include esphome-roro/network/ethernet_kincony_kc868_a8.yaml"
WIFI = "  #network: !include esphome-roro/network/wifi.yaml"
SYSMON_WIFI = "  #feature_sysmon_wifi:"


def replace_once(text: str, old: str, new: str) -> str:
    if old not in text:
        sys.exit(f"entry file changed, cannot find: {old.strip()}")
    return text.replace(old, new, 1)


def main(variant: str) -> None:
    text = (REPO / "ha-roro-controller.yaml").read_text(encoding="utf-8")
    if variant == "wifi":
        text = replace_once(text, ETHERNET, "  #network: !include esphome-roro/network/ethernet_kincony_kc868_a8.yaml")
        text = replace_once(text, WIFI, "  network: !include esphome-roro/network/wifi.yaml")
        text = replace_once(text, SYSMON_WIFI, "  feature_sysmon_wifi:")
    elif variant != "ethernet":
        sys.exit("variant must be ethernet or wifi")
    out = REPO / f"ci-{variant}.yaml"
    out.write_text(text, encoding="utf-8")
    print(out.name)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
