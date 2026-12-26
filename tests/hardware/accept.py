"""Run selected pin-free SSRTOS bench fixtures on one explicitly named CMSIS-DAP.

Legacy single-archive flow. Prefer tests/acceptance/bench.py for new runs.
Default is an offline plan. A programming run requires an existing build,
a confirmed board and a selected probe. All hardware access goes through
runner.py, including its image, protection-status and identity checks.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tomllib

import job_trace
import control_loop
import latency
import prepare
import record
import schedule_trace
import service_probe
import service_load
import swd

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "target/bench"
# Keep historical campaign membership immutable. Standalone RE captures
# get their own names and never satisfy an RC campaign requirement.
BOARDS = ("f407ve", "g474rc", "h743zi")
ORDINARY = ("realtime", "jobs", "frames", "blocks", "events", "adc", "timer", "partition", "observer", "boot", "endurance", "latency", "compact", "services", "telemetry", "firmware_check", "service_load", "control_loop")
CASES = (*ORDINARY, *prepare.GUARD)
ACTIONS = {"compact": "cycles", "latency": "cycles", "jobs": "cycles", "partition": "cycles", "service_load": "cycles", "control_loop": "cycles", "observer": "inspect"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def tool(name):
    folder = "dist" if (ROOT / "manifest.json").is_file() else "target/debug"
    return ROOT / folder / (name + (".exe" if os.name == "nt" else ""))


def read_json(path):
    return json.loads(path.read_bytes())


def workload(case):
    return "bench_core" if case == "endurance" else "bench_" + case


def fixture(board, case, directory):
    """Compare with the stock, no-pad workload without modifying the build tree."""
    name = board + "-" + case
    project = directory / name
    require(project.resolve(strict=True) == project.absolute(), "redirected project")
    with tempfile.TemporaryDirectory(prefix="ss-plan-") as temp:
        reference = prepare.prepare(board, case, Path(temp))
        for src in reference.iterdir():
            target = project / src.name
            require(target.resolve(strict=True) == target.absolute()
                    and target.read_bytes() == src.read_bytes(), "unexpected fixture input " + src.name)
    hw = tomllib.loads((project / "hardware.toml").read_text(encoding="utf-8"))
    syscfg = tomllib.loads((project / "system.toml").read_text(encoding="utf-8"))
    require(not hw.get("pins") and not any(d.get("pins") for d in hw.get("devices", [])),
            "fixture routes output pins")
    require(hw["mcu"] == prepare.BOARDS[board][0] and hw["board"] == "SWD-HSI", "board changed")
    require(syscfg["name"] == workload(case) and
            syscfg["mode"] == ("Protected" if case in prepare.GUARD else "Standard"), "wrong workload")
    return project


def offline(board, case, delta=False):
    project = fixture(board, case, ROOT / ("target/assurance/targets" if delta else "target/boards"))
    folder = project / ".ss" / "build"
    require(folder.resolve(strict=True) == folder, "redirected build")
    image = read_json(folder / "image.json")
    digest = hashlib.sha256((folder / "firmware.elf").read_bytes()).hexdigest()
    require(image["elf_sha256"] == digest and image["outcome"] == "IMAGE_CONSISTENT"
            and not image["simulation"] and image["mode"] == ("Protected" if case in prepare.GUARD else "Standard"), "invalid build")
    return project, digest


def validate_options(args):
    require(len(args.cases) == len(set(args.cases)), "duplicate fixture")
    if args.board == "g474re":
        require(args.cases and set(args.cases) <= set(prepare.RE_GUARD) and
                not (args.delta or args.baseline or args.progress), "unsupported G474RE fixture")
    require(0.25 <= args.seconds <= 120, "invalid sampling duration")
    require(not args.observe_only or len(args.cases) == 1, "retry exactly one observation")
    if args.delta:
        require(args.cases == ["lifecycle"] and not args.baseline and not args.progress,
                "delta requires only lifecycle")
    if args.progress:
        require(args.observe_only and args.cases == ["control_loop"] and not args.baseline,
                "progress requires one control_loop --observe-only without --baseline")
    if "endurance" in args.cases:
        require(len(args.cases) == 1 and not args.halt_check, "dedicated non-halting run required")
        if args.execute:
            path = ROOT / "tests/hardware/results" / f"{args.board}-endurance.json"
            require(not path.exists(), "previous run already recorded")
    if args.execute:
        require(args.confirm == prepare.BOARDS[args.board][0] + "@SWD-HSI", "confirm MCU@SWD-HSI")
        swd.interface(args.probe or "")


def invoke(command, name, role, serial, digest=None):
    # Raw logs are private, under target/. Never copy them to the public record.
    log = BENCH / f"{name}-{role}.log"
    require(log.resolve() == log, "redirected bench log")
    env = dict(os.environ, SSRTOS_SDK=str(ROOT), SSRTOS_CLI=str(tool("ss")))
    if digest is not None:
        env["SSRTOS_BENCH_ELF"] = digest
    try:
        run = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=300, env=env)
    except subprocess.TimeoutExpired:
        raise ValueError(f"{name} {role} timed out, check board state before retry") from None
    log.write_bytes(run.stderr)
    if run.returncode:
        error = (run.stderr or run.stdout).decode("utf-8", errors="replace").replace(serial, "[probe]")
        if not run.stderr:
            log.write_bytes(run.stdout)
        raise ValueError(f"{name} {role} failed, see {log.name} " + error.strip()[-300:])
    return json.loads(run.stdout)


def validate_observation(case, board, data, digest):
    require(data["result"] == "PASS" and data["matched_elf"] and data["elf"] == digest
            and data["cfsr"] == 0 and data["test"] == workload(case), "unexpected result")
    if case == "endurance":
        require(not data["halted_before_sampling"] and not data["halted_for_snapshots"]
                and len(data["coherent_samples"]) == 2 and min(data["coherent_samples"]) >= 2,
                "halted or incomplete endurance observation")
    if case in ("latency", "compact"):
        latency.replay(data)
    elif workload(case) in service_probe.PLANS:
        service_probe.replay(data)
    elif case == "jobs":
        job_trace.replay(data, prepare.BOARDS[board][2] * 1_000_000)
    elif case == "control_loop":
        control_loop.replay(data, prepare.BOARDS[board][2] * 1_000_000)
    elif case == "service_load":
        service_load.replay(data, prepare.BOARDS[board][2] * 1_000_000)
    elif case == "partition":
        schedule_trace.replay(data, prepare.BOARDS[board][2] * 1_000_000, simulated=False)
    elif case == "observer":
        snap = data["inspection"]
        require(not data["writes"] and not data["halted_for_sampling"] and not snap["simulation"]
                and snap["available"] and snap["generation"] == data["generation"]
                and len(snap["threads"]) == 4 and int(snap["ticks"]) >= 100
                and [f["age"] for f in snap["faults"]] == [1, 3, 5, 7]
                and all(f["entry"] == "Load_Run" and f["kind"] == 128 for f in snap["faults"]),
                "unexpected SSD1 thread or fault history")
    else:
        require({"ticks", "rounds"} <= data["delta"].keys() and
                all(0 < n < 0x80000000 for n in data["delta"].values()), "no reliable progress")


def settle(case):
    # Allow the 1024-entry trace to fill at 500 Hz, or the observer to publish.
    if workload(case) in service_probe.PLANS:
        # Allow the first batch or the scripted fault and recovery to finish.
        time.sleep(1.0 if case == "services" else 3.0)
    if case in ("io_trace", "lock_trace", "adc_trace"):
        time.sleep(12.0)  # Wait for the SSBT1 snapshot to be sealed.
    if case == "quota":
        time.sleep(6.0)  # Complete and freeze the first 512 dispatch intervals.
    if case in ("lifecycle", "dma_recovery"):
        time.sleep(2.25)  # At least 25 complete 40-tick frames at 500 Hz.
    if case in ("access", "records"):
        # 25 complete 60-tick windows at 500 Hz, including 20 after the fault.
        time.sleep(3.25)
    if case in ACTIONS:
        time.sleep({"partition": 2.5, "service_load": 1.85, "control_loop": 1.5, "jobs": 3.25, "observer": 1.0, "latency": 1.0, "compact": 1.0}[case])


def step(args, case, project, digest, action, call, *, scratch=None):
    """Shared live operation. The caller owns the log directory and result policy."""
    require(args.execute and args.confirm == prepare.BOARDS[args.board][0] + "@SWD-HSI",
            "live operation needs explicit execution and matching board")
    require(action in ("flash", ACTIONS.get(case, "observe")), "unexpected operation")
    require(action != "flash" or not args.observe_only, "retry cannot program the board")
    swd.interface(args.probe or "")
    flags = [str(project), "--adapter", "cmsis-dap", "--probe", args.probe,
             "--confirm", args.confirm, "--execute"]
    if action == "inspect":
        response = call([tool("ss"), "inspect", *flags, "--json"], action)
        require(response["ok"], "ss inspect failed")
        data = response["data"]
        with tempfile.TemporaryDirectory(prefix="ss-inspect-", dir=scratch) as temp:
            raw = Path(temp) / "ssd1.bin"
            raw.write_bytes(bytes.fromhex(data["raw_hex"]))
            check = call([tool("ss-verify"), project, "build", "--snapshot", raw], "snapshot")
            require(check["offline"] and check["inspection"] == data["inspection"], "SSD1 replay failed")
    else:
        if action == "observe":
            flags += ["--seconds", str(args.seconds)]
            if args.halt_check:
                flags.append("--halt-check")
        data = call([sys.executable, "-I", "tests/hardware/runner.py", action, *flags], action)
    require(data["elf"] == digest and data["board"] == args.confirm and data["probe"] == args.probe
            and data["model"] == prepare.BOARDS[args.board][0], "fixture or probe changed")
    return data


def archive_suffix(args, case):
    if args.progress:
        return "progress"
    if args.baseline:
        return "baseline"
    if args.delta:
        return "delta"
    return "quiet" if case == "boot" else ACTIONS.get(case, "observe")


def check_archives(args):
    # A conflict in the last fixture must not program the first one either.
    for case in args.cases:
        record.destination(f"{args.board}-{case}", archive_suffix(args, case))


def execute(args, case, project, digest):
    name = project.name
    suffix = archive_suffix(args, case)
    record.destination(name, suffix)
    record.check_capture(project, digest)

    def call(command, role):
        return invoke(command, name, role, args.probe, digest)

    def save(label, value):
        path = BENCH / f"{name}-{label}.json"
        path.write_text(json.dumps(value, indent=2)+"\n", encoding="utf-8", newline="\n")

    if args.observe_only:
        previous = read_json(BENCH / f"{name}-flash.json")
        require(previous["elf"] == digest and previous["probe"] == args.probe
                and previous["board"] == args.confirm and previous["verified"], "wrong prior program")
        if args.progress:
            archive = ROOT / "tests/hardware/results"
            require(not (archive / f"{name}-progress.json").exists(), "progress already archived")
            first = read_json(archive / f"{name}-cycles.json")
            require(first["program"] == {k: v for k, v in previous.items() if k != "probe"},
                    "prior program is not the one archived with the initial observation")
            initial = first["observation"]
            validate_observation(case, args.board, initial, digest)
    else:
        print("PROGRAM", name, digest[:16], flush=True)
        programmed = step(args, case, project, digest, "flash", call)
        require(programmed["verified"], "missing verification")
        save("flash", programmed)
        settle(case)

    data = step(args, case, project, digest, ACTIONS.get(case, "observe"), call)
    validate_observation(case, args.board, data, digest)
    if case == "control_loop":
        require(data["dispatches_per_job"] == (2 if args.baseline else 1),
                "expected two dispatches before port optimization and one after")
    if args.progress:
        seconds, delta = control_loop.progress(initial, data)
        print("ADVANCE", name, delta, "rounds in", seconds, "host seconds", flush=True)
    save(suffix, data)
    record.record(name, suffix)
    print("PASS", name, data.get("delta", data.get("count", data.get("generation"))), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("board", choices=(*BOARDS, "g474re"))
    parser.add_argument("cases", nargs="+", choices=CASES)
    parser.add_argument("--execute", action="store_true", help="program and observe the selected fixtures")
    parser.add_argument("--observe-only", action="store_true", help="retry one observation without flashing")
    parser.add_argument("--delta", action="store_true", help="measure the independently rebuilt lifecycle image")
    parser.add_argument("--baseline", action="store_true", help="store the initial latency benchmark separately")
    parser.add_argument("--progress", action="store_true",
                        help="archive a follow-up control_loop read, keeping the original cycles")
    parser.add_argument("--probe", help="exact CMSIS-DAP serial")
    parser.add_argument("--confirm", help="exact MCU@SWD-HSI")
    parser.add_argument("--seconds", type=float, default=2.15)
    parser.add_argument("--halt-check", action="store_true", help="briefly pause during ordinary snapshots")
    args = parser.parse_args()
    validate_options(args)
    if args.baseline:
        require(args.cases in (["latency"], ["service_load"], ["control_loop"]), "baseline requires one comparative fixture")
        baseline = ROOT / "tests/hardware/results" / f"{args.board}-{args.cases[0]}-baseline.json"
        require(not args.execute or not baseline.exists(), "a baseline is already archived")
    if args.execute:
        check_archives(args)
    plans = {c: offline(args.board, c, args.delta) for c in args.cases}
    if args.delta:
        name = args.board + "-lifecycle"
        archive = ROOT / "tests/hardware/results"
        previous = read_json(archive / f"{name}.json")
        require(previous["program"]["elf"] != plans["lifecycle"][1], "unchanged lifecycle ELF")
        require(not args.execute or not (archive / f"{name}-delta.json").exists(),
                "delta already archived")
    if args.execute:
        require(BENCH.resolve() == BENCH, "redirected bench directory")
        for project, digest in plans.values():
            record.check_capture(project, digest)
        BENCH.mkdir(exist_ok=True, parents=True)
    for case, (project, digest) in plans.items():
        if not args.execute:
            print("PLAN", project.name, digest[:16], ACTIONS.get(case, "observe"))
            continue
        require(offline(args.board, case, args.delta) == (project, digest), "fixture changed")
        execute(args, case, project, digest)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit("Bench stopped. " + str(error)) from None
