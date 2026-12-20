"""Exercise the community TMP102 C driver and real registration path without hardware."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from editor import ROOT, run
from packages import attach
from stepped_build import check_features

PROJECT = ROOT / "community/tmp102"
MANIFEST = "drivers/tmp102/driver.toml"
SOURCE = "drivers/tmp102/tmp102.c"
HEADER = "drivers/tmp102/tmp102.h"
HOOK = "Tmp102_WaitFirstSample"
APPLICATION = "sensor"
GRANT = {"device": "I2C1", "exclusive": True, "first": 72, "last": 72, "rights": ["read", "write"]}


def protocol(directory):
    binary = directory / "tmp102.exe"
    subprocess.run(["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wconversion",
                    "-Wsign-conversion", "-Wpedantic", "-I", ROOT / "sdk/c/include",
                    "-I", (PROJECT / SOURCE).parent, Path(__file__).with_suffix(".c"),
                    PROJECT / SOURCE, "-o", binary], check=True)
    subprocess.run([binary], check=True, timeout=15)


def register(path, original):
    args = (path, MANIFEST, APPLICATION)
    attach(*args, error="SS339")
    plan = attach(*args, "--grant")
    assert not plan["applied"] and plan["added_sources"] == [SOURCE]
    assert plan["added_permissions"] == [GRANT]
    assert set(plan["inputs"]) == {MANIFEST, SOURCE}
    assert run("editor", path) == original
    source = path / SOURCE
    saved = source.read_bytes()
    apply_args = (*args, "--grant", "--apply", "--expect", plan["plan"])
    try:
        source.write_bytes(saved + b"\n")
        attach(*apply_args, error="SS023")
        assert run("editor", path) == original
    finally:
        source.write_bytes(saved)
    done = attach(*apply_args)
    assert done["applied"] and done["saved"] == ["system.toml"]
    backup = Path(done["backup"], "system.toml").read_bytes().decode()
    assert backup == original["raw"]["system"]
    listed = run("driver", "list", path)
    assert listed == done["inventory"]
    owner, = listed["applications"]
    assert owner["initialization"] == [HOOK] and owner["app"] == APPLICATION
    package, = owner["packages"]
    assert package["sources"] == [SOURCE] and package["name"] == "tmp102"
    assert package["license"] == "NOASSERTION"
    active = run("editor", path)
    assert active["model"] == run("validate", path)
    app, = active["model"]["system"]["apps"]
    assert app["permissions"] == [GRANT] and app["drivers"] == [package]
    assert app["sources"] == ["sensor.c", SOURCE]
    assert active["raw"]["hardware"] == original["raw"]["hardware"]
    return active, backup


def check_denials(path, current):
    for mutation, code in (("read", "SS339"), ("write", "SS339"), ("address", "SS339"),
                           ("exclusive", "SS339"), ("mpu", "SS336"), ("step", "SS338"),
                           ("tick", "SS338"), ("permissions", "SS208")):
        model = copy.deepcopy(current["model"])
        cap = model["system"]["apps"][0]["permissions"][0]
        kernel = model["system"]["kernel"]
        if mutation in ("read", "write"):
            cap["rights"].remove(mutation)
        elif mutation == "address":
            cap.update(first=73, last=73)
        elif mutation == "exclusive":
            cap["exclusive"] = False
        elif mutation == "mpu":
            kernel.update(mpu=False, recovery=False)
        elif mutation == "step":
            model["hardware"]["devices"][0]["settings"]["stepped"] = 0
        elif mutation == "tick":
            kernel["tick_hz"] = 500
        else:
            kernel["enforce_permissions"] = False
        run("draft", path, data={"model": model, "revision": current["revision"]}, error=code)
    assert run("editor", path) == current
    print("PASS reviewed registration, stale plan, missing grant and eight incompatible drafts", flush=True)


def save(path, current, raw):
    request = {"revision": current["revision"], "raw": raw}
    preview = run("draft", path, data=request)
    assert run("editor", path) == current
    saved = run("save", path, data=request)
    assert saved["model"] == preview["model"] == run("validate", path)
    run("save", path, data=request, error="SS023")
    assert not run("driver", "list", path)["applications"]
    app, = saved["model"]["system"]["apps"]
    assert not app["permissions"] and not app.get("drivers") and app["sources"] == ["sensor.c"]
    return run("editor", path)


def symbols(elf):
    output = subprocess.check_output(["arm-none-eabi-nm", "--defined-only", elf], text=True)
    return {fields[-1]: int(fields[0], 16) for line in output.splitlines()
            if len(fields := line.split()) == 3}


def check_image(path, registered, enabled):
    result = run("build", path)
    checked = run("verify", path)
    assert checked["image"] == result["image"] == "IMAGE_CONSISTENT"
    out = path / ".ss/build"
    if enabled:
        check_features(result, bus=True)
    else:
        commands = json.loads((out / "commands.json").read_bytes())
        crates = {c[c.index("--crate-name") + 1] for c in commands if "--crate-name" in c}
        assert "runtime" in crates and not crates.intersection({"ss_stm32", "ss_driver"})
        assert not {arg for cmd in commands for arg in cmd}.intersection(
            {"ss_bus", "-DSS_BUS", 'feature="stepped-bus"'})
    app, = json.loads((out / "image.json").read_bytes())["applications"]
    dependencies = json.loads((out / "evidence.json").read_bytes())["dependencies"][APPLICATION]
    kernel = symbols(out / "firmware.elf")
    local = symbols(out / "app_0/app.elf")
    functions = {HOOK, "Tmp102_TryRead", "Tmp102_Cancel"}
    bus = {"ss_driver_i2c_start", "ss_driver_bus_cancel", "ss_driver_bus_poll_try"}
    assert not functions.intersection(kernel) and "Sensor_Run" in local
    assert bus.intersection(kernel) == (bus if enabled else set())
    assert functions.intersection(local) == (functions if registered else set())
    for name in [SOURCE, HEADER]:
        entry = "project/" + name
        if registered:
            assert dependencies[entry] == hashlib.sha256((path / name).read_bytes()).hexdigest()
        else:
            assert entry not in dependencies
    if registered:
        contract, = app["drivers"]
        assert contract["name"] == "tmp102" and contract["entry"] == (local[HOOK] | 1)
        slot = app["partition"]
        assert all(slot["flash"] <= local[f] < slot["flash"] + slot["flash_bytes"] for f in functions)
        header = path / HEADER
        original = header.read_bytes()
        try:
            header.write_bytes(original + b"\n")
            run("verify", path, error="SS454")
        finally:
            header.write_bytes(original)
        assert run("verify", path)["image"] == "IMAGE_CONSISTENT"
    else:
        assert not app.get("drivers")
    sizes = result["flash_programmed"], result["ram_reserved"], app["flash_image_bytes"]
    print(f"PASS registered={registered} I2C1={enabled} Flash/RAM/app={sizes}", flush=True)
    return sizes


def main(directory, elf):
    protocol(directory)
    path = directory / "thermometer"
    shutil.copytree(PROJECT, path, ignore=shutil.ignore_patterns(".ss"))
    original = run("editor", path)
    assert not run("driver", "list", path)["applications"]
    current, backup = register(path, original)
    check_denials(path, current)
    if elf:
        full = check_image(path, True, True)
    bare = save(path, current, dict(current["raw"], system=backup))
    assert bare["model"] == original["model"]
    if elf:
        bus = check_image(path, False, True)
        assert full[2] > bus[2]
    # This example has no other devices or users. Drop this board binding
    # separately. Merely unregistering the package does not free I2C1 pins.
    raw = dict(bare["raw"], hardware=bare["raw"]["hardware"].split("[pins]")[0].rstrip() + "\n")
    off = save(path, bare, raw)["model"]["hardware"]
    assert not off["devices"] and not off["pins"] and not off["external"]
    if elf:
        idle = check_image(path, False, False)
        assert bus[0] > idle[0]
    print("PASS versioned rollback, grant removal and separate controller removal")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", action="store_true", help="also cross-build and verify three MPU images")
    with tempfile.TemporaryDirectory(prefix="ss_tmp102_") as folder:
        main(Path(folder), parser.parse_args().elf)
