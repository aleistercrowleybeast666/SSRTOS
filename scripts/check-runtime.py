"""Extra Cortex-M application, device and scheduling checks. No board access."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import runpy
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "scripts/check-cortex-m.py"
RUNNER = runpy.run_path(str(CORE))
GROUPS = {
    "peripherals": [
        "tests/host/adc.py --matrix", "tests/host/packages.py --matrix",
        "tests/host/device_grants.py --matrix", "tests/host/timer_control.py --matrix",
        "tests/host/sd_read.py", "tests/host/guard_profiles.py",
    ],
    "ipc": [
        "tests/host/frames.py", "tests/host/ipc_matrix.py", "tests/host/byte_ipc.py",
        "tests/host/block_ipc.py", "tests/host/event_ipc.py", "tests/host/service_matrix.py",
    ],
    "deadlines": [
        "tests/host/realtime.py", "tests/host/latency.py", "tests/host/control.py",
        "tests/host/ready_dynamic.py", "tests/host/compact_profiles.py",
        "tests/host/job_sampling.py --matrix",
    ],
    "traces": [
        "tests/host/observer.py --matrix", "tests/host/partition_trace.py --check",
        "tests/host/partition_trace.py --matrix", "tests/host/self_test.py",
    ],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("groups", nargs="+", choices=GROUPS)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if not __debug__ or len(set(args.groups)) != len(args.groups):
        parser.error("enable assertions and choose distinct groups")
    if args.list:
        for group in args.groups:
            print(group, *GROUPS[group], sep="\n  ")
        return
    if args.output:
        folder = args.output.resolve()
        folder.mkdir(exist_ok=False, parents=True)
    else:
        home = ROOT / "target/acceptance"
        home.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="runtime-", dir=home))
    print("Output", folder, flush=True)
    summary = dict(schema=1, git=RUNNER["revision"](), board_execution=False, checks=[],
                   runner=sha256(CORE.read_bytes()).hexdigest(),
                   extension=sha256(Path(__file__).read_bytes()).hexdigest())
    for group in args.groups:
        for command in GROUPS[group]:
            row = RUNNER["run"](command, folder)
            summary["checks"].append(dict(group=group, **row))
            (folder / "checks.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                                encoding="utf-8", newline="\n")
    counts = Counter(r["status"] for r in summary["checks"])
    print("Completed", dict(counts))
    if set(counts) != {"PASS"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
