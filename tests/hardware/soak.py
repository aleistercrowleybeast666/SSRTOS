"""Take non-halting snapshots of an already verified, archived bench image.

Uses the recorded image even if a more recent SDK is being developed. No
program, halt, reset or memory write command is sent to the target.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
import time
import tomllib
import swd

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "tests/hardware/results"
BENCH = ROOT / "target/bench"


def take(name, label, serial, confirm, seconds):
    if (not re.fullmatch(r"(?:f407ve|g474rc|h743zi)-(?:core|soak|endurance|dma)", name)
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", label)):
        raise ValueError("unsupported soak case or label")
    path = RESULTS / f"{name}-{label}.json"
    if path.exists():
        raise ValueError("use a distinct label for a new sample")
    record = json.loads((RESULTS / f"{name}.json").read_bytes())
    flash = json.loads((BENCH / f"{name}-flash.json").read_bytes())
    if not serial or flash.pop("probe") != serial or not confirm or flash["board"] != confirm:
        raise ValueError("wrong probe or board")
    model = flash["model"]
    if (not record["hardware"] or not flash["verified"] or flash != record["program"]
            or flash["status"] != "STANDARD" or not re.fullmatch("[0-9a-f]{64}", flash["elf"])):
        raise ValueError("unverified flash record")
    archive = BENCH / "artifacts" / name / flash["elf"][:16]
    system = tomllib.loads((archive / "system.toml").read_text(encoding="utf-8"))
    hardware = tomllib.loads((archive / "hardware.toml").read_text(encoding="utf-8"))
    test = "bench_dma" if name.endswith("-dma") else "bench_core"
    if (archive.resolve(strict=True) != archive or system["name"] != test
            or system["kernel"]["tick_hz"] != 1000 or hardware.get("pins")
            or hardware["mcu"] != model or f'{model}@{hardware["board"]}' != confirm
            or json.loads((archive / "report.json").read_bytes())["simulation"]):
        raise ValueError("unexpected archive")
    raw = (archive / "firmware.elf").read_bytes()
    if hashlib.sha256(raw).hexdigest() != flash["elf"]:
        raise ValueError("archived ELF changed")
    ranges = swd.flash_ranges(raw, model, hardware["flash_bytes"])
    if [[hex(a), len(data)] for a, data in ranges] != flash["segments"]:
        raise ValueError("archived segments changed")
    image = json.loads((archive / "image.json").read_bytes())
    live = swd.identify(serial, model)
    if any(flash[k] != v for k, v in live.items()):
        raise ValueError("unexpected live target")
    with tempfile.TemporaryDirectory(prefix="ss-soak-") as d:
        elf = Path(d) / "firmware.elf"
        elf.write_bytes(raw)
        result = swd.observe(serial, model, elf, ranges, test, seconds, False, image)
    if result["status_address"] != record["observation"]["status_address"]:
        raise ValueError("unexpected status address")
    obs = dict(board=confirm, model=model, **live, elf=flash["elf"], **result,
               observed_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    report = dict(hardware=True, program=flash, observation=obs)
    with path.open("x", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(report, indent=2) + "\n")
    print(path.name, result["snapshots"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("name")
    parser.add_argument("--label", required=True)
    parser.add_argument("--probe", required=True)
    parser.add_argument("--confirm", required=True)
    parser.add_argument("--seconds", default=2.0, type=float)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if args.execute:
        take(args.name, args.label, args.probe, args.confirm, args.seconds)
    else:
        print("Dry run. Use --execute for non-halting SWD snapshots of the specified archive.")
