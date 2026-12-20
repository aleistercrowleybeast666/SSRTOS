"""Standard memory heartbeat for three fixed, pin-free images. Explicit opt-in for SWD."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import time
import tomllib

import pipeline_bench as demo
from pipeline_bench import bench, digest, replay, require, swd

INPUTS = demo.SAVED.with_name("minimal_inputs.json")
SAVED = demo.SAVED.with_name("minimal.json")
SCHEMA = "ssrtos-heartbeat-v1"
GAP_MS = 1650
# Only the exact no-pad fixture inspected for this run. A changed layout
# requires a new review before opening a probe, even with a valid new build.
INPUT_SHA = "a3c8be69d3df0a859ad78dfdda7eeab531f31ac64913df0d173ec434c856e984"


def reference(board):
    require(board in demo.BOARDS and digest(INPUTS) == INPUT_SHA, "unreviewed heartbeat fixture")
    data = replay.read(INPUTS)
    require(data["schema"] == "ssrtos-heartbeat-inputs-v1" and data["boards"].keys() == set(demo.BOARDS)
            and data["firmware_inputs"] == replay.read(demo.pack["BASELINE"])["revision"], "wrong input scope")
    ref = data["boards"][board]
    model, _, mhz, *_ = demo.pack["prepare"].BOARDS[board]
    with tempfile.TemporaryDirectory(prefix="ss-heartbeat-") as tmp:
        project = demo.pack["common"]["projects"](board, Path(tmp).resolve())[0]
        hardware = tomllib.loads((project / "hardware.toml").read_text(encoding="utf-8"))
        system = tomllib.loads((project / "system.toml").read_text(encoding="utf-8"))
        require({f.name: digest(f) for f in project.iterdir()} == ref["project"]
                and hardware["mcu"] == model == ref["model"] and hardware["board"] == "SWD-HSI"
                and not hardware.get("devices") and not hardware.get("pins")
                and hardware["cpu_hz"] == mhz * 1_000_000 and hardware["flash_bytes"] == 131072
                and system["mode"] == "Standard" and system["kernel"]["tick_hz"] == 1000
                and system["kernel"]["compact_stack"] is True, "different heartbeat program")
    return ref


def bind(board, project, ref):
    out = bench.local(project / ".ss/build")
    elf = bench.local(out / "firmware.elf")
    image = replay.read(bench.local(out / "image.json"))
    inputs = replay.read(bench.local(out / "evidence.json"))["inputs"]
    require(inputs["sdk"] == replay.read(demo.pack["BASELINE"])["sdk"] and inputs["project"] == ref["project"]
            and all(digest(bench.local(project / name)) == value for name, value in ref["project"].items()),
            "different SDK or project")
    require(image == replay.read(bench.local(project / "prebuilt/image.json"))
            and image["mode"] == "Standard" and image["simulation"] is False
            and image["outcome"] == "IMAGE_CONSISTENT" and image["ram"]["compact_stack_active"] is True
            and image["flash"]["programmed_bytes"] == ref["flash"]
            and image["ram"]["loaded_or_reserved"] == ref["ram"]
            and all(image[k + "_sha256"] == ref[k] for k in ("elf", "bin"))
            and image["configuration_sha256"] == ref["config"], "not the reviewed image")
    for ext in ("elf", "hex", "bin"):
        name = "firmware." + ext
        require(digest(bench.local(out / name)) == image[ext + "_sha256"]
                == digest(bench.local(project / "prebuilt" / name)), "nonmatching target " + ext)
    segments = swd.flash_ranges(elf.read_bytes(), ref["model"], 131072)
    ram = swd.DEVICES[ref["model"]].ram
    require([[hex(addr), len(body)] for addr, body in segments] == ref["segments"]
            and swd.address_of(elf, "heartbeat", 4, ram, ram + ref["ram"]) == ref["address"],
            "heartbeat symbol or load ranges differ")
    return segments


def check_program(ref, p):
    require(p["model"] == ref["model"] and p["board"] == ref["model"] + "@SWD-HSI"
            and p["verified"] is True and p["artifact"] == "PASS" and p["status"] == "STANDARD"
            and p["mode"] == "Standard" and p["lean_theorems"] is None
            and p["rdp"] == "aa" and p["write_protection"] is False and "probe" not in p
            and all(p[k] == ref[k] for k in ("elf", "config", "segments")), "wrong program receipt")
    replay.utc(p["observed_utc"])


def check(board, ref, row):
    expected = replay.read(demo.SAVED)["boards"][board]["program"]
    device = swd.DEVICES[ref["model"]]
    p, cpu = row["program"], row["cpu"]
    check_program(ref, p)
    require(row["schema"] == SCHEMA and row["board"] == board and row["inputs"] == INPUT_SHA
            and row["address"] == ref["address"] and all(p[k] == expected[k]
                 for k in ("model", "cpuid", "idcode", "flash_kib_observed")), "wrong board or scope")
    require(cpu["matched_elf"] is True and cpu["halted_before_sampling"] is True
            and cpu["halted_for_snapshots"] is True and cpu["flash_kib_observed"] == p["flash_kib_observed"]
            and cpu["vtor"] == "0x8000000" and type(cpu["cfsr"]) is int and cpu["cfsr"] == 0
            and cpu["hsi_field"] is True and int(cpu["rcc_cfgr_raw"], 16) & device.sws_mask == device.hsi
            and int(cpu["ccr"], 16) & (3 << 16) == 0
            and cpu["systick_load"] == demo.pack["prepare"].BOARDS[board][2] * 1000 - 1, "wrong CPU state")
    pairs = row["samples"]
    require(len(pairs) == 2 and row["gap_ms"] == GAP_MS, "wrong sample interval")
    for pair in pairs:
        require(len(pair) == 2 and pair[0] == pair[1]
                and all(len(v) == 1 and type(v[0]) is int and 0 < v[0] <= 0xffffffff for v in pair),
                "expected matching nonzero 32-bit heartbeat reads")
    first, last = (pair[0][0] for pair in pairs)
    require(2 <= last - first <= 6, "heartbeat did not advance within smoke-test tolerance")
    replay.utc(row["utc"])
    require(row["utc"] >= p["observed_utc"], "sampling predates program")
    return first, last


def attempt(args):
    require(args.project and args.run_id and args.probe, "provide project, probe and run ID")
    swd.interface(args.probe)
    ref = reference(args.board)
    model = ref["model"]
    require(args.confirm == model + "@SWD-HSI" or (not args.execute and args.confirm is None), "wrong model")
    private = bench.location(args.run_id)
    require(not private.exists() and args.probe.casefold() not in args.run_id, "use a new private run ID")
    project = bench.local(Path(args.project).absolute())
    segments = bind(args.board, project, ref)
    previous = None
    if args.observe_only:
        previous = replay.read(bench.local(bench.location(args.observe_only) / "receipt.json"))
        require(previous["probe"] == args.probe, "wrong previous probe")
        check_program(ref, {k: v for k, v in previous.items() if k != "probe"})
    if not args.execute:
        return dict(model=model, expected_elf=ref["elf"], read_at=hex(ref["address"]), dry_run=True,
                    plan="observe" if previous else "program and observe")
    require(args.confirm == model + "@SWD-HSI" and args.expect_elf == ref["elf"], "confirm model and ELF")
    private.mkdir(parents=True, exist_ok=False)
    with bench.exclusive(args.probe), tempfile.TemporaryDirectory(prefix="ss-heartbeat-") as tmp:
        before = swd.confirm_core(args.probe, model)
        expected = replay.read(demo.SAVED)["boards"][args.board]["program"]
        require(all(before[k] == expected[k] for k in ("cpuid", "idcode")), "different CPU revision")
        receipt = previous or demo.program(args, project, ref, private)
        require(receipt["probe"] == args.probe and all(receipt[k] == v for k, v in before.items()),
                "different CPU or probe")
        public = {k: v for k, v in receipt.items() if k != "probe"}
        check_program(ref, public)
        if not previous:
            time.sleep(1.1)
        cpu, pairs = swd.read_status(args.probe, model, ref["address"], 1, GAP_MS / 1000, segments,
                                     Path(tmp).resolve(), halt_check=True)
        require(swd.confirm_core(args.probe, model) == before, "device changed while observing")
        row = dict(schema=SCHEMA, board=args.board, inputs=INPUT_SHA, address=ref["address"], program=public,
                   samples=pairs, gap_ms=GAP_MS, cpu=cpu, utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        bench.create(private / "observation.json", row)
        first, last = check(args.board, ref, row)
        return dict(model=model, observed="PASS", dry_run=False, flashed=previous is None, elf=ref["elf"],
                    first=first, last=last, matched_elf=cpu["matched_elf"])


def review(data):
    originals = replay.read(demo.SAVED)
    demo.review(originals)
    require(data["schema"] == "ssrtos-heartbeat-checkpoints-v1" and data["inputs"] == INPUT_SHA
            and data["prior"] == digest(demo.SAVED) and set(data["boards"]) == set(demo.BOARDS),
            "unexpected reference set")
    summary = {}
    fields = {"samples", "gap_ms", "utc", "cpu"}
    for board, stages in data["boards"].items():
        old = originals["boards"][board]
        ref = reference(board)
        first, again = stages["minimal"], stages["again"]
        prior, last = stages["before"], stages["restored"]
        require(set(again) == set(prior) == fields and set(last) == fields | {"program"},
                "invalid observation fields")
        start, end = demo.check(old | prior)
        a, b = check(board, ref, first)
        c, d = check(board, ref, first | again)
        restored = demo.check(old | last)
        require(start[0] > old["again"]["samples"][1][0][0] and c > b
                and old["again"]["utc"] < prior["utc"] <= first["program"]["observed_utc"]
                and first["utc"] < again["utc"] <= last["program"]["observed_utc"] <= last["utc"],
                "missing progress, or observations out of order")
        require(all(old["program"][k] == last["program"][k] for k in ("cpuid", "idcode", "flash_kib_observed")),
                "wrong device after restore")
        summary[board] = dict(before=[start[0], end[0]], heartbeat=[a, b, c, d],
                              restored=[item[0] for item in restored])
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="review saved results without probing")
    action.add_argument("--board", choices=demo.BOARDS, action=bench.OneValue)
    for option in ("project", "probe", "confirm", "run-id", "expect-elf", "observe-only"):
        parser.add_argument("--" + option, action=bench.OneValue)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if args.check:
        require(not args.execute, "offline check only")
        print("PASS archived heartbeat and Protected restoration", review(replay.read(SAVED)))
    else:
        print(json.dumps(attempt(args), sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, subprocess.SubprocessError, RuntimeError) as error:
        raise SystemExit("Heartbeat bench stopped: " + str(error)) from None
