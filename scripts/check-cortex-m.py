"""Reproducible subsystem checks. This command never opens a physical probe."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
GROUPS = {
    "rust": [
        "cargo test --locked --offline --workspace --all-features -j 1",
        "cargo clippy --locked --offline --workspace --all-targets --all-features -j 1 -- -D warnings",
    ],
    "ports": [
        "scripts/check-port-sources.py --rust --cross --json",
        "tests/host/port_static.py --rust --cross",
    ],
    "cpu": [
        "tests/host/port_contract.py --cross --qemu",
        "tests/host/fill_blocks.py",
    ],
    "bench": [
        "tests/host/bench.py", "tests/host/bench_runs.py", "tests/host/swd_identity.py",
        "tests/host/publications.py", "tests/host/checkpoint_replay.py",
        "tests/host/firmware_identity.py", "tests/host/quota_trace.py",
        "tests/host/interval_trace.py", "tests/host/lock_recovery.py",
    ],
    "interfaces": [
        "tests/host/cli_help.py", "tests/host/editor.py", "tests/host/service_policy.py",
        "tests/host/console_rx.py", "tests/host/record_ports.py", "tests/host/starters.py",
        "tests/host/rust_sdk.py", "tests/host/tutorial.py", "tests/host/port_schedule.py",
    ],
    "devices": [
        "tests/host/stepped_stand.py", "tests/host/stepped_io.py",
        "tests/host/adc_window.py", "tests/host/bench_profiles.py",
        "tests/host/packages.py --matrix", "tests/host/budget_timer.py --elf",
    ],
    "artifacts": [
        "tests/host/scopes.py", "tests/host/incremental.py", "tests/host/loaded_control.py",
    ],
    "models": [
        "lake build", "tests/acceptance/ram_model.py --json",
        "tests/acceptance/calendar_model.py --json", "tests/acceptance/meter_model.py --json",
        "tests/acceptance/dma_model.py --glue --json",
    ],
    "templates": [
        "tests/host/all_examples.py --stm32 --temporary --output target/acceptance/STM32.json",
        "tests/host/starters.py --build",
    ],
    "records": [
        "scripts/check-review.py --records-only --assurance",
        "tests/acceptance/replay.py --json",
    ],
}


def revision():
    if (ROOT / "manifest.json").is_file():
        return json.loads((ROOT / "manifest.json").read_bytes()).get("git")
    if (ROOT / ".git").exists():
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    return None


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run(command, folder):
    args = shlex.split(command)
    cwd = ROOT
    env = os.environ.copy()
    env["SSRTOS_SDK"] = str(ROOT)
    exe = "ss.exe" if os.name == "nt" else "ss"
    env["SSRTOS_CLI"] = str(ROOT / ("dist" if (ROOT / "manifest.json").is_file() else "target/debug") / exe)
    item = dict(command=command, started=utc(), status="UNKNOWN")
    if args[0].endswith(".py"):
        item["script_sha256"] = sha256((ROOT / args[0]).read_bytes()).hexdigest()
        args.insert(0, sys.executable)
    elif args[0] == "lake":
        cwd = ROOT / "proof"
    elif args[0] == "cargo":
        env["CARGO_INCREMENTAL"] = "0"
    print("RUN", command, flush=True)
    try:
        result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=7200)
    except (OSError, subprocess.TimeoutExpired) as error:
        print("UNKNOWN", command, str(error), flush=True)
        item["ended"] = utc()
        return item
    item.update(ended=utc(), exit_code=result.returncode, stdout_sha256=sha256(result.stdout).hexdigest(),
                stderr_sha256=sha256(result.stderr).hexdigest(), status="FAIL" if result.returncode else "PASS")
    log = result.stdout.decode("utf8", "replace")
    if command.startswith("cargo test "):
        values = re.findall(r"test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored", log)
        if not values and item["status"] == "PASS":
            item["status"] = "UNKNOWN"
        if values:
            item["rust_tests"] = dict(zip(("passed", "failed", "ignored"),
                                          (sum(map(int, group)) for group in zip(*values)), strict=True))
    if command.endswith("--json") and item["status"] == "PASS":
        try:
            evidence = json.loads(result.stdout)
            name = Path(command.split()[0]).stem + ".json"
            body = json.dumps(evidence, sort_keys=True, separators=(",", ":"))
            item["result_sha256"] = sha256(body.encode()).hexdigest()
            (folder / name).write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n",
                                       encoding="utf-8", newline="\n")
        except (ValueError, OSError):
            item["status"] = "UNKNOWN"
    if item["status"] != "PASS":
        print(log[-1400:], result.stderr.decode("utf8", "replace")[-1800:], flush=True)
    elif not command.endswith("--json"):
        for line in log.splitlines():
            if line.startswith(("PASS", "Verified")):
                print(line[:180], flush=True)
    print(item["status"], command, item.get("rust_tests", ""), flush=True)
    return item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("groups", nargs="*", help="space-separated check groups")
    parser.add_argument("--list", action="store_true", help="list commands without running")
    parser.add_argument("--output", type=Path, help="new results directory, defaults to target/acceptance")
    options = parser.parse_args()
    if options.list:
        for name, commands in GROUPS.items():
            print(name, *commands, sep="\n  ")
        return
    groups = options.groups or ["ports"]
    if not __debug__ or len(groups) != len(set(groups)) or not set(groups) <= set(GROUPS):
        parser.error("enable assertions and choose distinct names from --list")
    if options.output:
        folder = options.output.resolve()
        folder.mkdir(parents=True, exist_ok=False)
    else:
        base = ROOT / "target/acceptance"
        base.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="review-", dir=base))
    print("Output", folder, flush=True)
    results = dict(schema=1, git=revision(), runner=sha256(Path(__file__).read_bytes()).hexdigest(),
                   board_execution=False, checks=[])
    for group in groups:
        for command in GROUPS[group]:
            item = run(command, folder)
            results["checks"].append(dict(group=group, **item))
            (folder / "checks.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n",
                                               encoding="utf-8", newline="\n")
    counts = Counter(r["status"] for r in results["checks"])
    print("Completed", dict(counts))
    if set(counts) != {"PASS"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
