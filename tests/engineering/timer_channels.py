"""Paired TI inputs, per-channel filters and PWM2, no physical I/O."""
from argparse import ArgumentParser
from pathlib import Path
import struct
import tomllib

from arm_fixture import ROOT, build, command, need, sha, suite
import timer_build

IOC = ROOT / "tests/host/fixtures/timer-mixed.ioc"
ERROR = "native instance parameters mismatch"


def imported(path, protected):
    options = ["--enable", "TIM3"]
    owner = "client" if protected else "blink"
    mode = "protected" if protected else "standard"
    review = command("assess", IOC, *options)[mode]["starter"]
    need(review["status"] == "PASS", review.get("reason"))
    expected = {(0, "read"), (0, "manage"), (1, "read"), (2, "read"), (3, "write"), (4, "write")}
    actual = set()
    for grant in review["grants"][owner]:
        need(grant["device"] == "TIM3" and grant["exclusive"], grant)
        for endpoint in range(grant["first"], grant["last"]+1):
            actual.update((endpoint, r) for r in grant["rights"])
    need(actual == expected, actual)
    args = ["new", path, review["template"], "--owner", owner, "--ioc", IOC, *options]
    stage = command(*args, "--preview")
    command(*args, "--review", stage["review"])
    delta = command("import-ioc", IOC, path)
    need(not delta["changes"] and not delta["conflicts"], str(delta["conflicts"])[:200])
    hw = path / "hardware.toml"
    original = hw.read_text("utf8")
    t = tomllib.loads(original)
    need(set(t["pins"]) == {"PA6", "PB0", "PB1"}, t["pins"])
    invalid = [
        ("ic1_div = 2", "ic1_div = 3", "capture event divider"),
        ("ic2_filter = 12", "ic2_filter = 16", "fit ICxF"),
        ("indirect = 2", "indirect = 0", "match every channel"),
        ("indirect = 2", "indirect = 6", "physical TI input"),
        ("falling = 2", "falling = 2\nboth_edges = 2", "without falling"),
        ("pwm2 = 8", "pwm2 = 2", "subset of the PWM"),
    ]
    for old, new, message in invalid:
        need(old in original, old)
        hw.write_text(original.replace(old, new), "utf8")
        command("validate", path, reject=message)
    hw.write_text(original, "utf8", newline="\n")
    result = build(path, {}, ("IP_ROUTES", [29, 30, 31, 33, 35, 37, 38, 39], ERROR))
    from arm_fixture import table
    data = table(path/".ss/build/firmware.elf", "IP_ROUTES")
    controls = struct.unpack_from("<6I", data, 16)
    need(controls == (16000000, 15, 1000, 0xc2030c, 0x20000220, 0x09080400), controls)
    result.update(ioc=sha(IOC), grants=sorted(actual), plan=controls, rejected=len(invalid))
    return result


def one(path, case):
    protected = case.endswith("protected")
    if case.startswith("import_"):
        return imported(path, protected)
    if case == "old_f407":
        return build(path, timer_build.fixture("f407", False))
    board = case.split("_")[0]
    files = timer_build.fixture(board, protected)
    hw = files["hardware.toml"]
    hw = hw.replace("input_filter=3", "ic1_filter=3,ic2_filter=9")
    polarity = "falling=4" if board == "f103" else "both_edges=4"
    hw = hw.replace("falling=4", polarity+",ic3_filter=13,ic3_div=8,pwm2=2")
    files["hardware.toml"] = hw
    return build(path, files, ("IP_ROUTES", [30, 31, 33, 35, 38, 39], ERROR))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()
    suite(["import_standard", "f103_standard", "old_f407", "import_protected",
           "h743_protected", "g474_protected"], one, options.out, 3)
