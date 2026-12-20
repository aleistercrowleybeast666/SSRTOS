"""Exercise ADC state selection, timer contracts and synthetic evidence without SWD."""
import argparse
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

from device_grants import board as hardware, grant, project
from editor import ROOT, run
from stepped_build import check_features
from image_check import alter
from packages import store
sys.path.insert(0, str(ROOT / "tests/hardware"))
import adc_window as bench


def refused(call, *args):
    try:
        call(*args)
    except ValueError:
        return
    raise AssertionError("expected an invalid bench plan or record to be rejected")


def fake(model, n):
    # Deliberate parser inputs only, never written or reported as board evidence.
    return [0x53534157, 1, 0, n, 40 * (n - 1) + 21, 0, 11, n, n, n - 1, n - 1, n, n,
            bench.scope(model)["channel"], 1500, 1400, 1600, 3, 6, 110, 1200, 32000, n]


def parser_checks(model):
    first, second = fake(model, 9), fake(model, 37)
    torn = first.copy()
    torn[7] = 0
    rows = bench.snapshots([[torn, first], [second]], model)
    delta = bench.progress(rows, model)
    assert delta["rounds"] == delta["timeouts"] == delta["timer_wraps"] == 28
    result = dict(test="bench_adc_window", events=[], result="PASS", scope=bench.scope(model),
                  vtor="0x8000000", cfsr=0, matched_elf=True, frequency_measured=False,
                  systick_load=bench.BOARDS[bench.NAMES[model]][2] // 500 - 1,
                  snapshots=rows, delta=delta)
    bench.replay(result, model)
    refused(bench.snapshots, [[torn], [second]], model)
    refused(bench.snapshots, [[first[:-1]], [second]], model)
    refused(bench.progress, rows[:1], model)
    refused(bench.progress, rows[::-1], model)
    refused(bench.progress, [rows[0], rows[0]], model)
    for i, key in enumerate(bench.FIELDS):
        bad = deepcopy(result)
        bad["snapshots"][0][key] = 2500 if key == "stopped" else (0 if first[i] else 1)
        refused(bench.replay, bad, model)
    for key, value in (("scope", {"external_pads": True}), ("delta", {}), ("events", [1]),
                       ("vtor", "0x0"), ("matched_elf", False), ("frequency_measured", True),
                       ("cfsr", 1), ("test", "bench_adc")):
        refused(bench.replay, dict(result, **{key: value}), model)
    for key, value in (("maximum", 1599), ("minimum", 1401), ("max_polls", 5),
                       ("peak_svc_counts", 1199), ("counts_per_tick", 32001)):
        bad = deepcopy(result)
        bad["snapshots"][1][key] = value
        refused(bench.replay, bad, model)


def check(path, profile, matrix):
    path.mkdir()
    base = bench.layout(profile)
    hw_path = path / "hardware.toml"
    store(hw_path, "".join(f"{k} = {v!r}\n" for k, v in base.items()))
    bench.materialize(profile, path)
    raw = hw_path.read_text(encoding="ascii")
    hw = tomllib.loads(raw)
    system = tomllib.loads((path / "system.toml").read_text(encoding="ascii"))
    bench.validate_plan(hw, system)
    parser_checks(base["mcu"])
    for invalid in (dict(hw, pins={"PA0": "ADC1_IN0"}), dict(hw, ram_bytes=8192),
                    dict(hw, devices=hw["devices"][:1]), dict(hw, board="custom")):
        refused(bench.validate_plan, invalid, system)
    refused(bench.validate_plan, hw, dict(system, mode="Standard"))
    for settings in ("stepped = 0", "stepped = 2"):
        store(hw_path, raw.replace("stepped = 1", settings))
        run("validate", path, error="SS208")
    store(hw_path, raw.replace(", stepped = 1", ""))
    run("validate", path)  # Protected defaults to a staged ADC.
    store(hw_path, raw)
    run("validate", path)
    if matrix:
        image = run("build", path)
        proof = run("verify", path)
        assert image["image"] == proof["image"] == "IMAGE_CONSISTENT"
        assert not proof.get("hardware_verified", False)
        check_features(image, protected=True, adc=True)
    print("PASS", profile, "internal ADC, comparator and synthetic decoder",
          "with cross-build" if matrix else "", flush=True)


def opt_in(path, matrix):
    hw = hardware("f103", "ADC1", False).replace("init=1", "init=1,stepped=1")
    project(path, hw, [grant("ADC1", "read", 17)])
    run("validate", path)
    run("test", path, error="SS512")
    system = path / "system.toml"
    source = system.read_text()
    for replacement in ("enforce_permissions=false", "tickless=true\nenforce_permissions=true"):
        store(system, source.replace("enforce_permissions=true", replacement))
        run("validate", path, error="SS208")
    store(system, source)
    if matrix:
        image = run("build", path)
        proof = run("verify", path)
        assert image["image"] == proof["image"] == "IMAGE_CONSISTENT"
        check_features(image, adc=True)
        out = path / ".ss/build"
        # ADC rows encode the staged selection in their kind-specific field.
        alter(out, (out / "firmware.elf").read_bytes(), "ss_table_DEVICES", 10)
        bad = subprocess.run([ROOT / "target/debug/ss-verify", path], capture_output=True)
        assert bad.returncode == 4 and b"device table mismatch" in bad.stdout + bad.stderr
    print("PASS F103 Standard stepped ADC selection and refusals", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-adc-", dir=ROOT / "target") as work:
        for name in bench.CHANNELS:
            check(Path(work) / name, name, args.matrix)
        opt_in(Path(work) / "f103", args.matrix)
