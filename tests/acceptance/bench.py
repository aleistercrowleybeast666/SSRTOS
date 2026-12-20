"""One pin-free CMSIS-DAP bench attempt. Offline unless --execute is explicit.

Each attempt uses a fresh --run-id. Retry just the observation with a new ID
and --observe-only ORIGINAL_ID. Raw files stay under target/bench-runs.
"""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/hardware"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import accept
import prepare
import record
import replay
import swd
from accept import require

# Only short, fixed fixtures. No UART, display or external memory pins.
CASES = ("core", "dma", *(c for c in accept.CASES if c != "endurance"))
RUNS = ROOT / "target/bench-runs"


def local(path):
    require(path.resolve() == path and not path.is_symlink(), "redirected bench input or output")
    return path


def location(identifier):
    require(re.fullmatch("[a-z0-9][a-z0-9_-]{0,47}", identifier)
            and not re.fullmatch("con|prn|aux|nul|com[0-9]|lpt[0-9]", identifier), "invalid run ID")
    return local(RUNS / identifier)


def create(path, data):
    content = json.dumps(data, sort_keys=True, indent=2, allow_nan=False, ensure_ascii=False) + "\n"
    with local(path).open("xb") as out:
        out.write(content.encode("utf8"))


@contextmanager
def exclusive(probe):
    # Prevent this launcher from interleaving two attempts on one probe.
    # The OS releases this advisory lock on close, even after a crash.
    directory = local(RUNS / ".locks")
    directory.mkdir(exist_ok=True)
    name = sha256(probe.casefold().encode("ascii")).hexdigest()
    with local(directory / name).open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class OneValue(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error("repeated argument " + option_string)
        setattr(namespace, self.dest, values)


def options(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("board", choices=accept.BOARDS)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--probe", action=OneValue, required=True, help="one exact CMSIS-DAP serial")
    parser.add_argument("--run-id", action=OneValue, required=True, help="unused local ID, lowercase letters, digits, '-' or '_'")
    parser.add_argument("--expect-elf", action=OneValue, help="optional SHA-256 from the offline plan")
    parser.add_argument("--execute", action="store_true", help="program and observe, or retry observation only")
    parser.add_argument("--observe-only", action=OneValue, metavar="ORIGINAL_ID", help="use a verified previous programming receipt")
    parser.add_argument("--confirm", action=OneValue, help="exact MCU@SWD-HSI required for execution")
    parser.add_argument("--seconds", type=float, default=2.15, help="observation interval in seconds")
    parser.add_argument("--halt-check", action="store_true", help="brief halt during ordinary SWD observations")
    args = parser.parse_args(argv)
    swd.interface(args.probe)
    require(args.expect_elf is None or replay.digest(args.expect_elf), "invalid ELF SHA-256")
    expected = prepare.BOARDS[args.board][0] + "@SWD-HSI"
    require(args.confirm == expected or (not args.execute and args.confirm is None), "confirm " + expected)
    require(0.25 <= args.seconds <= 120, "invalid sample duration")
    require(not args.halt_check or args.case not in accept.ACTIONS, "--halt-check only for ordinary observations")
    require(not location(args.run_id).exists(), "run ID already used")
    if args.observe_only is not None:
        require(location(args.observe_only).is_dir(), "no original programming run")
    for name in (args.run_id, args.observe_only or ""):
        require(args.probe.casefold() not in name, "do not put the probe serial in a run ID")
    return args


@dataclass(frozen=True)
class Artifact:
    project: Path
    elf: str
    config: str
    segments: list
    manifest: str
    image: dict
    source: dict


def bind(board, case):
    """Bind local inputs only. The runner independently invokes ss verify before SWD."""
    project, digest = accept.offline(board, case)
    build = project / ".ss/build"
    hw, system = replay.plan(board, case)
    raw = local(build / "firmware.elf").read_bytes()
    image = replay.read(local(build / "image.json"))
    evidence_path = local(build / "evidence.json")
    manifest = sha256(evidence_path.read_bytes()).hexdigest()
    evidence = replay.read(evidence_path)
    require(local(build / ".complete").read_text(encoding="ascii").strip() == manifest
            and evidence["schema"] == 2 and evidence["simulation"] is False
            and evidence["files"]["image.json"] == sha256((build / "image.json").read_bytes()).hexdigest()
            and evidence["files"]["firmware.elf"] == sha256(raw).hexdigest() == digest == image["elf_sha256"]
            and image["mode"] == system["mode"] and replay.digest(image["configuration_sha256"]),
            "incomplete or changed build")
    ranges = swd.flash_ranges(raw, hw["mcu"], hw["flash_bytes"])
    segments = [[hex(base), len(data)] for base, data in ranges]
    summary = dict(flash=image["flash"]["programmed_bytes"], ram=image["ram"]["loaded_or_reserved"],
                   cache=image["cache"], timer=image["time_enforcement"])
    inputs = json.dumps(evidence["inputs"], sort_keys=True, separators=(",", ":")).encode()
    source = dict(commands=evidence["command_digest"], inputs=sha256(inputs).hexdigest(),
                  kernel=evidence["kernel"], toolchain=evidence["toolchain"])
    replay.check_image(dict(mode=system["mode"], segments=segments), dict(image=summary, source=source), hw, system)
    return Artifact(project, digest, image["configuration_sha256"], segments, manifest, summary, source)


def check_program(args, build, program):
    require(program["probe"] == args.probe and program["elf"] == build.elf
            and program["config"] == build.config and program["segments"] == build.segments,
            "program receipt does not match the selected probe and image")
    replay.check_program(args.board, args.case, record.public(program, args.probe))


def receipt(args, build, program):
    check_program(args, build, program)
    return dict(board=args.board, case=args.case, run=args.observe_only or args.run_id,
                evidence=build.manifest, program=program)


def prior_program(args, build):
    raw = local(location(args.observe_only) / "raw")
    saved = replay.read(local(raw / "receipt.json"))
    program = replay.read(local(raw / "flash.stdout"))
    require(saved == receipt(args, build, program), "unmatched programming receipt")
    return program


def invoke(command, role, raw, digest):
    env = dict(os.environ, SSRTOS_SDK=str(ROOT), SSRTOS_CLI=str(accept.tool("ss")),
               SSRTOS_BENCH_ELF=digest, TMP=str(raw), TEMP=str(raw), TMPDIR=str(raw))
    output = local(raw / (role + ".stdout"))
    with output.open("xb") as out, local(raw / (role + ".stderr")).open("xb") as err:
        subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                       timeout=300, check=True)
    return replay.read(output)


def attempt(args, build, previous):
    require(args.execute and (previous is None) == (args.observe_only is None), "invalid live operation")
    directory = location(args.run_id)
    directory.mkdir(parents=True, exist_ok=False)
    raw = local(directory / "raw")
    raw.mkdir()
    action = accept.ACTIONS.get(args.case, "observe")
    info = dict(schema=1, run_id=args.run_id, board=args.board, case=args.case, action=action,
                observe_only=args.observe_only, elf=build.elf)
    create(raw / "plan.json", dict(info, probe=args.probe, confirm=args.confirm, evidence=build.manifest,
                                   seconds=args.seconds, halt_check=args.halt_check))

    def call(command, role):
        return invoke(command, role, raw, build.elf)

    stage = "preflight"
    try:
        with exclusive(args.probe):
            require(bind(args.board, args.case) == build, "project changed after planning")
            if previous is None:
                stage = "flash"
                program = accept.step(args, args.case, build.project, build.elf, "flash", call)
                create(raw / "receipt.json", receipt(args, build, program))
                accept.settle(args.case)
            else:
                program = prior_program(args, build)
                require(program == previous, "program receipt changed")
            stage = action
            data = accept.step(args, args.case, build.project, build.elf, action, call, scratch=raw)
        stage = "replay"
        require(bind(args.board, args.case) == build, "project changed during observation")
        if action == "observe":
            require(data["interval_s"] == args.seconds and data["halted_for_snapshots"] is args.halt_check,
                    "unexpected observation interval or halt policy")
        if args.case == "control_loop":
            require(data["dispatches_per_job"] == 1, "unexpected control loop profile")
        mode = replay.plan(args.board, args.case)[1]["mode"]
        pair = record.paired(program, data, mode, build.elf)
        report = record.public(dict(info, **pair, image=build.image, source=build.source), args.probe)
        replay.verify("current", build.project.name, report)
    except (ValueError, KeyError, TypeError, IndexError, AssertionError, OSError, struct.error,
            subprocess.SubprocessError) as error:
        status = "UNKNOWN" if isinstance(error, (OSError, subprocess.SubprocessError)) else "FAIL"
        create(directory / "public.json", dict(info, status=status, stage=stage))
        create(raw / "error.json", dict(error=type(error).__name__, detail=str(error)))
        raise ValueError(f"{status} at {stage}. Inspect private logs for this run") from None
    create(directory / "public.json", dict(report, status="PASS"))
    print("PASS", build.project.name, action, args.run_id, build.elf)


def main(argv=None):
    args = options(argv)
    name = f"{args.board}-{args.case}"
    hw, system = replay.plan(args.board, args.case)
    expected = local(ROOT / "target/boards" / name / ".ss/build")
    if not args.execute and not args.observe_only and not args.expect_elf and not expected.exists():
        print("PLAN", name, system["mode"], hw["mcu"] + "@SWD-HSI", "artifact UNKNOWN, prepare and build first")
        return
    build = bind(args.board, args.case)
    require(args.expect_elf is None or args.expect_elf == build.elf, "ELF differs from the approved plan")
    previous = prior_program(args, build) if args.observe_only else None
    if not args.execute:
        print("PLAN", name, system["mode"], hw["mcu"] + "@SWD-HSI", build.elf,
              "observe only" if previous else "program and observe", accept.ACTIONS.get(args.case, "observe"))
        return
    attempt(args, build, previous)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, IndexError, TypeError, OSError, struct.error):
        raise SystemExit("Bench stopped. Check the local build, receipt and run directory.") from None
    except ValueError as error:
        raise SystemExit("Bench stopped. " + str(error)) from None
