"""One optional three-stage demo observation. Offline until --execute and --confirm.

Use the project in the Protected example pack. Its prebuilt reference never gets
programmed directly. Only the matching, verified normal build may be flashed.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import time

from types import SimpleNamespace

# The host and acceptance suites both have a bench.py. Select the adjacent one.
bench = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("bench.py"))))
ROOT, replay, require, swd = bench.ROOT, bench.replay, bench.require, bench.swd

sys.path.insert(0, str(ROOT / "scripts"))
pack = runpy.run_path(str(ROOT / "scripts/build-protected.py"))
BOARDS = pack["common"]["BOARDS"]
SAVED = pack["BASELINE"].with_name("pipeline.json")
SCHEMA = "ssrtos-pipeline-v1"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fixture(board):
    with tempfile.TemporaryDirectory(prefix="ss-pipeline-source-") as temp:
        project = pack["projects"](board, Path(temp).resolve())["pipeline"]
        hw = pack["prepare"].BOARDS[board]
        pack["contract"](project, hw[0], 0)
        return hw[0], hw[2] * 1_000_000 // 500, {p.name: digest(p) for p in project.iterdir()}


def average(n):
    require(type(n) is int and 16 <= n <= 1_000_000, "sample counter outside the short test")
    value = 0
    for i in range(1, n+1):
        value = (value + ((i * 307) & 4095)) // 2
    return value


def check_program(board, meta, p):
    model, unit, sources = fixture(board)
    d = swd.DEVICES[model]
    require(meta["project"] == sources and meta["unit"] == unit, "different project or timer unit")
    require(model == p["model"] and p["board"] == model + "@SWD-HSI"
            and re.fullmatch("[a-f0-9]{8}", p["cpuid"]) and int(p["cpuid"], 16) >> 4 & 4095 == d.part
            and re.fullmatch("[a-f0-9]{8}", p["idcode"]) and int(p["idcode"], 16) & 4095 == d.device,
            "wrong CPU or MCU")
    densities = {d.kib, 512} if board == "g474rc" else {d.kib}
    require(p["flash_kib_observed"] in densities and p["rdp"] == "aa" and p["write_protection"] is False
            and p["verified"] is True and "probe" not in p, "unverified device or protection state")
    require(p["mode"] == "Protected" and p["status"] == "PROTECTED" and p["artifact"] == "PASS"
            and type(p["lean_theorems"]) is int and p["lean_theorems"] > 0
            and all(meta[k] == p[k] and replay.digest(p[k]) for k in ("elf", "config"))
            and replay.digest(meta["observer"]) and replay.digest(meta["bin"]), "unverified build")
    require(p["segments"] == meta["segments"] and p["segments"][0][0] == "0x8000000", "missing vectors")
    end = 0x08000000
    for text, count in p["segments"]:
        start = int(text, 16)
        require(text == hex(start) and type(count) is int and end <= start < start + count <= 0x08020000,
                "noncontiguous bank, overlap or invalid LOAD segment")
        end = start + count
    replay.utc(p["observed_utc"])


def check(row):
    board, meta, program = row["board"], row["image"], row["program"]
    require(row["schema"] == SCHEMA and board in BOARDS, "unknown board profile")
    check_program(board, meta, program)
    info, groups = row["cpu"], row["samples"]
    base = swd.DEVICES[program["model"]].ram
    # In this fixed demo the observer is the third 16 KiB bank and its first object is the report.
    require(row["address"] == base + meta["ram_bank"] - 3 * 16384
            and type(meta["flash"]) is int and 0 < meta["flash"] <= sum(n for _, n in meta["segments"])
            and type(meta["ram"]) is int and 3 * 16384 < meta["ram"] <= meta["ram_bank"]
            and meta["ram_bank"] == pack["prepare"].BOARDS[board][-1] * 1024, "invalid observer location")
    device = swd.DEVICES[program["model"]]
    require(info["matched_elf"] is True and info["halted_for_snapshots"] is True
            and int(info["rcc_cfgr_raw"], 16) & device.sws_mask == device.hsi
            and int(info["ccr"], 16) & (3 << 16) == 0
            and info["halted_before_sampling"] is True and info["hsi_field"] is True
            and info["flash_kib_observed"] == program["flash_kib_observed"] and info["vtor"] == "0x8000000"
            and type(info["cfsr"]) is int and info["cfsr"] == 0 and info["systick_load"] == meta["unit"] - 1,
            "CPU evidence mismatch")
    require(len(groups) == 2 and all(len(g) == 2 and g[0] == g[1] for g in groups),
            "need two matching copies at each observation")
    for grp in groups:
        for item in grp:
            require(len(item) == 3 and all(type(v) is int and 0 <= v <= 0xffffffff for v in item), "bad word")
        n, result, failure = grp[0]
        require(failure == 0 and result == average(n), "wrong output or recorded failure")
    require(groups[1][0][0] > groups[0][0][0] and row["gap_ms"] == 2150, "no forward progress")
    replay.utc(row["utc"])
    require(row["utc"] >= program["observed_utc"], "observation predates program")
    return groups[0][0], groups[1][0]


def bind(board, project, folder):
    model, unit, inputs = fixture(board)
    out = bench.local(project / ".ss/build")
    main = bench.local(out / "firmware.elf")
    evidence = replay.read(bench.local(out / "evidence.json"))
    image = replay.read(bench.local(out / "image.json"))
    require(evidence["inputs"]["sdk"] == replay.read(pack["BASELINE"])["sdk"]
            and evidence["inputs"]["project"] == inputs
            and all(digest(bench.local(project / k)) == v for k, v in inputs.items()), "different demo source")
    require(image == replay.read(bench.local(project / "prebuilt/image.json"))
            and all(digest(bench.local(out / ("firmware." + ext))) == image[ext + "_sha256"] ==
                    digest(bench.local(project / "prebuilt" / ("firmware." + ext)))
                    for ext in ("elf", "bin", "hex")), "not the bundled target")
    require(image["mode"] == "Protected" and image["simulation"] is False
            and image["outcome"] == "IMAGE_CONSISTENT" and image["time_enforcement"]["unit_counts"] == unit
            and image["time_enforcement"]["forced_compare_vector"] is True, "wrong artifact")
    segments = swd.flash_ranges(main.read_bytes(), model, 131072)
    address = swd.application_symbol(out, folder, image, "observer", "s_pipeline", 12)
    app, = [a for a in image["applications"] if a["name"] == "observer"]
    meta = dict(project=inputs, unit=unit, elf=image["elf_sha256"], config=image["configuration_sha256"],
                bin=image["bin_sha256"], segments=[[hex(a), len(b)] for a, b in segments],
                observer=app["elf_sha256"], ram_bank=image["ram"]["capacity"],
                flash=image["flash"]["programmed_bytes"], ram=image["ram"]["loaded_or_reserved"])
    return meta, address, segments


def program(args, project, meta, private):
    cli = Path(os.environ.get("SSRTOS_CLI") or bench.accept.tool("ss")).resolve(strict=True)
    env = dict(os.environ, SSRTOS_SDK=str(ROOT), SSRTOS_CLI=str(cli), SSRTOS_BENCH_ELF=meta["elf"])
    command = [cli, "flash", project, "--adapter", "cmsis-dap", "--probe", args.probe,
               "--confirm", args.confirm, "--execute", "--json"]
    response = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=420)
    (private / "flash.stdout").write_bytes(response.stdout)
    (private / "flash.stderr").write_bytes(response.stderr)
    require(response.returncode == 0, "flash failed, inspect private log for " + args.run_id)
    report = json.loads(response.stdout)
    require(report["ok"] is True and report["data"]["dry_run"] is False and report["data"]["status"] == 0,
            "missing programming response")
    receipt = json.loads(report["data"]["output"])
    bench.create(private / "receipt.json", receipt)
    return receipt


def attempt(args):
    require(args.board in BOARDS and args.project and args.run_id and args.probe, "specify project, probe and run")
    swd.interface(args.probe)
    model = fixture(args.board)[0]
    require(args.confirm == model + "@SWD-HSI" or (not args.execute and args.confirm is None), "wrong target")
    private = bench.location(args.run_id)
    require(not private.exists() and args.probe.casefold() not in args.run_id, "use a new, private run ID")
    project = bench.local(Path(args.project).absolute())
    with tempfile.TemporaryDirectory(prefix="ss-pipeline-") as temp:
        folder = Path(temp).resolve()
        meta, address, segments = bind(args.board, project, folder)
        previous = None
        if args.observe_only:
            previous = replay.read(bench.local(bench.location(args.observe_only) / "receipt.json"))
            require(previous["probe"] == args.probe and previous["elf"] == meta["elf"], "wrong prior receipt")
        if not args.execute:
            return dict(model=model, expected_elf=meta["elf"], read_at=hex(address),
                        dry_run=True, plan="observe" if previous else "program and observe")
        require(args.confirm == model + "@SWD-HSI" and args.expect_elf == meta["elf"], "confirm board and ELF")
        private.mkdir(parents=True, exist_ok=False)
        with bench.exclusive(args.probe):
            before = swd.confirm_core(args.probe, model)
            receipt = previous or program(args, project, meta, private)
            require(receipt["probe"] == args.probe and all(receipt[k] == v for k, v in before.items()),
                    "unexpected probe or core")
            public = {k: v for k, v in receipt.items() if k != "probe"}
            check_program(args.board, meta, public)
            if not previous:
                time.sleep(2.6)  # 16 frames at 500 Hz need 1.92 s of nominal target time.
            info, groups = swd.read_status(args.probe, model, address, 3, 2.15, segments, folder, halt_check=True)
            require(swd.confirm_core(args.probe, model) == before, "target changed after observation")
            data = dict(schema=SCHEMA, board=args.board, image=meta, program=public, address=address, gap_ms=2150,
                        samples=groups, cpu=info, utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            bench.create(private / "observation.json", data)
            first, last = check(data)
            return dict(model=model, dry_run=False, observed="PASS", flashed=previous is None,
                        elf=meta["elf"], first=first, last=last, matched_elf=info["matched_elf"])



def review(data):
    require(data["schema"] == "ssrtos-pipeline-checkpoints-v1"
            and data["boards"].keys() == set(BOARDS)
            and re.fullmatch("[0-9a-f]{40}", data["build_revision"])
            and data["board_inputs"] == replay.read(pack["BASELINE"])["revision"]
            and set(data["tools"]) == {"ss.exe", "ss-verify.exe"}
            and all(replay.digest(v) for v in data["tools"].values()), "wrong build scope")
    summaries = {}
    for board, row in data["boards"].items():
        require(row["board"] == board and row["again"].keys() == {"samples", "cpu", "utc", "gap_ms"},
                "inconsistent follow-up")
        first1, last1 = check(row)
        first2, last2 = check(row | row["again"])
        require(row["utc"] < row["again"]["utc"] and first2[0] > last1[0], "no later progress")
        summaries[board] = (first1, last1, first2, last2)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="inspect saved data offline")
    group.add_argument("--board", choices=BOARDS, action=bench.OneValue)
    for option in ("project", "probe", "confirm", "run-id", "expect-elf", "observe-only"):
        parser.add_argument("--" + option, action=bench.OneValue)
    parser.add_argument("--execute", action="store_true", help="perform the confirmed hardware test")
    args = parser.parse_args()
    if args.check:
        require(not args.execute, "offline check only")
        for board, samples in review(replay.read(SAVED)).items():
            print(board, "PASS saved paired snapshots", *samples)
        return
    print(json.dumps(attempt(args), sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, subprocess.SubprocessError, RuntimeError) as error:
        raise SystemExit("Pipeline bench stopped: " + str(error)) from None
