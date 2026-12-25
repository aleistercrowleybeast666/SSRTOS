"""Dual-owner cross-channel QEMU check, no target build, firmware patch or probe."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import alpha_support as c
from alpha_support import require
import dual

PIN = "73cbc8088ab266d6659fd82c95d2e4b208938aecb67e39aa3fe0a7e08c087ce7"
FILES = c.HERE / "mixstore"
SAVED = c.RECORDS / "mixstore.json"
BINARY = '    { name = "binary", direction = "%s", data_type = "BinaryRecord", message_bytes = 64, schema_version = 1, accepts = ["Queue"] },\n'


def project(out):
    dual.make(out)
    for src in FILES.glob("*.c"):
        require((out / src.name).is_file(), "unknown source")
        shutil.copyfile(src, out / src.name)
    sys = out / "system.toml"
    value = sys.read_text("utf8")
    for direction in ("Input", "Output"):
        pos = f'    {{ name = "log", direction = "{direction}",'
        require(value.count(pos) == 1, "missing diagnostic lane")
        value = value.replace(pos, BINARY % direction + pos)
    for old, new in (
        ("expected_faults = 0", "expected_faults = 6"),
        ("slots = 16", "slots = 4"), ("slots = 8", "slots = 4"),
        ("routes = [", 'routes = [\n    { source = "control.binary", kind = "Binary", file = 2, slots = 4, priority = 2 },'),
        ('[[connections]]\nfrom = "control.log"', '''[[connections]]
from = "control.binary"
to = "audit.binary"
channel = "Queue"
capacity = 1
max_age_ticks = 240

[[connections]]
from = "control.log"''')):
        require(value.count(old) == 1, "template drift")
        value = value.replace(old, new)
    sys.write_text(value, "utf8", newline="\n")

CASES = {
    "order": ("system.toml", "priority = 2 }", "priority = 6 }", 32),
    "capacity": ("system.toml", 'to = "audit.binary"\nchannel = "Queue"\ncapacity = 1',
                 'to = "audit.binary"\nchannel = "Queue"\ncapacity = 2', 14),
    "missing-full": ("audit.c", "code == 25u", "code == 250u", 34),
}


def mutant(out, name):
    project(out)
    filename, a, b, why = CASES[name]
    file = out / filename
    text = file.read_text("utf8")
    require(text.count(a) == 1, "fixture mismatch")
    file.write_text(text.replace(a, b), "utf8", newline="\n")
    return why


def observe_negative(folder):
    out = folder / ".ss/simulation.pending"
    raw = (out / "debugger.log").read_text("utf8", errors="replace")
    lines = [line for line in raw.splitlines() if line.startswith(("RESULT ", "FAULT "))]
    return dict(project=c.files(folder), elf=c.digest(out / "firmware.elf"),
                services=c.digest(out / "services.json"), log=lines)


def observe(folder, controls):
    out = folder / ".ss/simulation"
    row = dual.record(folder, c.now())
    image = c.read(out / "image.json")
    require(image["mode"] == "Protected" and image["outcome"] == "IMAGE_CONSISTENT" and image["simulation"],
            "wrong output profile")
    for suffix in ("elf", "bin", "hex"):
        require(c.digest(out / ("firmware." + suffix)) == image[suffix + "_sha256"], "changed firmware")
    for i, app in enumerate(image["applications"]):
        for suffix in ("elf", "bin"):
            require(c.digest(out / f"app_{i}" / ("app." + suffix)) == app[suffix + "_sha256"], "app mismatch")
    plan = c.read(out / "services.json")
    require(plan["mpu"] and plan["mode"] == "Protected" and plan["implicit_threads"] == 0 and
            [(app["name"], len(app["threads"])) for app in plan["apps"]] ==
            [("control", 1), ("card", 1), ("audit", 1)], "unexpected service thread")
    return dict(scope="QEMU_RAM_ONLY", success=row, instances=plan["background"]["instances"],
                theorems=(out / "Evidence.lean").read_text("utf8").count("theorem "),
                bin=image["bin_sha256"], hex=image["hex_sha256"],
                controls={k: observe_negative(v) for k, v in controls.items()})


def run(work):
    work.mkdir(parents=True, exist_ok=False)
    folder = work / "dual"
    project(folder)
    dual.simulate(folder)
    controls = {}
    for case in CASES:
        dest = work / case
        mutant(dest, case)
        proc = subprocess.run([os.environ.get("SSRTOS_CLI", "ss"), "test", dest, "--json"],
                              timeout=210, capture_output=True)
        require(proc.returncode == 1 and json.loads(proc.stdout)["code"] == "SS508",
                "expected failed self-test for " + case)
        controls[case] = dest
    return observe(folder, controls)


def check(data, *, fresh=False):
    row = data["success"]
    sources, hw, config = c.describe(project)
    sdk = c.lineage.current() if fresh else c.lineage.campaign()
    for name in ("ss_probe.h", "ss_context_probe.h"):
        path = "tests/simulation/include/" + name
        sdk[path] = c.digest(c.ROOT / path)
    require(hw["mcu"] == "STM32F407VET6" and config["mode"] == "Protected"
            and config["self_test"]["expected_faults"] == 6 and data["scope"] == "QEMU_RAM_ONLY"
            and c.replay.utc(row["verified"]) and data["theorems"] == 140
            and row["project"] == sources and row["inputs"] == c.identity(dict(project=sources, sdk=sdk))
            and row["test"] == "PASS", "changed scope or inputs")
    samples, journal = data["instances"]
    require([(x["owner"], x["backend"], x["buffer_bytes"], x["budget_ticks"], x["worker_ticks"])
             for x in (samples, journal)] == [("card", "Ram", 1024, 14, 11), ("audit", "Ram", 1536, 15, 12)],
            "owner, memory or budget drift")
    logs = journal["channels"]
    require([(x["route"]["kind"], x["route"]["priority"], x["queue"]["capacity"], x["queue"]["overflow"])
             for x in logs] == [("Fault", 0, 2, "reject"), ("Binary", 2, 1, "reject"), ("Log", 5, 2, "drop_oldest")],
            "incorrect priority or pressure")
    log = row["log"]
    require("netduinoplus2" in log[0] and log[1:3] == ["ICOUNT shift=0,align=off,sleep=off", "ENTRY QEMU exec,nochain"]
            and len(log) == 14 and log[-1] == "RESULT 0 FAULTS 6"
            and all(log[4+i].startswith(f"THREAD {i} pc=") for i in range(3))
            and all(log[7+i].startswith(f"FAULT {i+1} kind=6 ") for i in range(6)), "wrong exit or fault count")
    require(data["controls"].keys() == CASES.keys(), "missing live control")
    for name, test in data["controls"].items():
        expected = CASES[name][3]
        faults = int(name == "missing-full")
        require(test["project"] == c.describe(mutant, name)[0]
                and test["elf"] != row["elf"] and c.replay.digest(test["elf"]) and c.replay.digest(test["services"])
                and len(test["log"]) == faults + 1 and test["log"][-1] == f"RESULT {expected} FAULTS {faults}"
                and (not faults or test["log"][0].startswith("FAULT 1 kind=6 ")), "incorrect control " + name)
    require(all(c.replay.digest(k) for k in (data["bin"], data["hex"], row["elf"], row["services"], row["tools"])),
            "malformed evidence digest")
    stable = deepcopy(data)
    del stable["success"]["verified"]
    require(c.identity(stable) == PIN, "unreviewed measurement " + c.identity(stable))


def controls(data, *, fresh=False):
    changes = [
        lambda d: d.update(scope="TARGET"),
        lambda d: d.update(theorems=0),
        lambda d: d["instances"][0].update(owner="audit"),
        lambda d: d["instances"][1]["channels"][2]["queue"].update(overflow="reject"),
        lambda d: d["success"]["log"].pop(6),
        lambda d: d["success"]["log"].pop(7),
        lambda d: d["success"].update(elf="0" * 64),
        lambda d: d["success"].update(inputs="0" * 64),
        lambda d: d["controls"].pop("order"),
        lambda d: d["controls"]["missing-full"]["log"].pop(),
        lambda d: d["controls"]["capacity"].update(log=["RESULT 0 FAULTS 0"]),
    ]
    for change in changes:
        bad = deepcopy(data)
        change(bad)
        try:
            check(bad, fresh=fresh)
        except ValueError:
            continue
        raise ValueError("unexpected acceptance of altered record")
    print("PASS", len(changes), "offline refusal cases")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, help="fresh folder for a live QEMU run")
    parser.add_argument("--out", type=Path, help="new result, requires --run")
    args = parser.parse_args()
    require(not args.out or args.run, "--run required")
    data = run(args.run.resolve()) if args.run else c.read(SAVED)
    check(data, fresh=bool(args.run))
    controls(data, fresh=bool(args.run))
    if args.out:
        c.write_new(args.out, data)
    print("PASS shared Fault, Binary and Log, 48 frames, 6 owner recoveries, three QEMU rejection cases",
          "live" if args.run else "records")
