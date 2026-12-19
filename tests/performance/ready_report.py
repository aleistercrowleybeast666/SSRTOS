"""Recheck SSReady and compare its executable model to CoreState on 4096 fresh states."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "tests/performance/results/ready-grid.json"
FILES = ("kernel/src/scheduler.rs", "kernel/tests/ready_word.rs", "proof/SSReady.lean",
         "tests/performance/ReadyGrid.lean", "tests/performance/ready_report.py")
ALLOWED = {"propext", "Quot.sound", "Classical.choice"}


def run(*cmd, **env):
    p = subprocess.run(cmd, cwd=ROOT, env={**os.environ, **env}, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=180)
    if p.returncode:
        raise RuntimeError(p.stdout[-3000:])
    return p.stdout


def digest(data):
    return hashlib.sha256(data).hexdigest()


def audit(source, log):
    expected = set(re.findall(r"^theorem (\w+)", source, re.MULTILINE))
    if not {"rqAllLevels", "rqPriorityAndFifo", "rqIdle", "rqDispatch", "rqLinearCost",
            "rqCycleEnvelope", "rqUpdateShape"}.issubset(expected):
        raise ValueError("missing ready queue theorem")
    deps = {}
    for line in log.splitlines():
        row = re.fullmatch(r"'SS\.(\w+)' (?:depends on axioms: \[(.*)\]|does not depend on any axioms)", line)
        if not row:
            if line.strip():
                raise ValueError("unexpected Lean output " + line)
            continue
        name, values = row.groups()
        used = values.split(", ") if values else []
        if name in deps or not set(used).issubset(ALLOWED):
            raise ValueError("unexpected declaration dependency")
        deps[name] = sorted(used)
    if set(deps) != expected:
        raise ValueError("incomplete dependencies")
    return deps


def decode(text, width):
    records = []
    for line in text.splitlines():
        line = line.removeprefix(".")  # cargo test -q prints the previous test marker without a newline
        if line.startswith("RQ1 "):
            fields = tuple(map(int, line.split()[1:]))
            if len(fields) != width or fields[:2] != divmod(len(records), 64):
                raise ValueError("incomplete or misordered schedule")
            records.append(fields)
    if len(records) != 4096:
        raise ValueError("missing schedule samples")
    return records


def compare(rust, lean):
    counts = {"idle": 0, "alternate": 0, "retain_over_candidate": 0, "rotate": 0,
              "masked_previous": 0, "no_thread_allowed": 0, "all_levels": 0}
    winners = set()
    max_levels, max_members = 0, 0
    if len(lean) != len(rust) or len(lean) != 4096:
        raise ValueError("record count")
    for record, expected in zip(rust, lean):
        if record != expected[:8]:
            raise ValueError(f"Rust {record} differs from Lean {expected}")
        k, i, n, word, mask, old, rotate, tid, best, levels, members = expected
        if not 0 <= levels <= members <= n <= 32 or levels > word.bit_count():
            raise ValueError("operation count exceeds certified limit")
        if tid != 255 and not (0 <= tid < n and mask >> tid & 1):
            raise ValueError("ineligible result")
        if tid != best and (rotate or tid != old or best == 255):
            raise ValueError("invalid retention")
        if tid == 255:
            counts["idle"] += 1
        else:
            winners.add(tid)
            counts["alternate"] += tid != old
        counts["retain_over_candidate"] += tid != best
        counts["rotate"] += rotate
        counts["masked_previous"] += old != 255 and not (mask >> old & 1)
        counts["no_thread_allowed"] += mask == 0
        counts["all_levels"] += levels == 32
        max_levels, max_members = max(max_levels, levels), max(max_members, members)
    if winners != set(range(32)) or not all(counts.values()):
        raise ValueError("incomplete decision coverage")
    encoded = lambda rows: json.dumps(rows, separators=(",", ":")).encode("ascii")
    return {"agreements": len(lean), "distinct_winners": len(winners), "overlapping_cases": counts,
            "max_modeled_levels": max_levels, "max_modeled_thread_tests": max_members,
            "common_trace_sha256": digest(encoded(rust)), "full_model_sha256": digest(encoded(lean))}


def check_controls(rust, lean):
    def fails(host, reference):
        try:
            compare(host, reference)
        except ValueError:
            return
        raise AssertionError("corrupted selector trace accepted")
    fails(rust[:-1], lean)
    fails(rust, lean[1:])
    for col in range(8):
        bad = list(rust)
        values = list(bad[2047])
        values[col] ^= 1
        bad[2047] = tuple(values)
        fails(bad, lean)
    for col in (9, 10):
        bad = list(lean)
        values = list(bad[0])
        values[col] = 33
        bad[0] = tuple(values)
        fails(rust, bad)
    return 12


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    hashes = {s: digest((ROOT / s).read_bytes()) for s in FILES}
    rust = decode(run("cargo", "test", "--locked", "-q", "-p", "ss-kernel", "--test",
                      "ready_word", "--", "--nocapture", "--test-threads=1", SS_READY_TRACE="1"), 8)
    with tempfile.TemporaryDirectory(prefix="ss-ready-") as tmp:
        cmd = ["lean", "-t0", "-j2", "-DwarningAsError=true"]
        log = run(*cmd, "-o", str(Path(tmp) / "SSReady.olean"), "proof/SSReady.lean")
        dependencies = audit((ROOT / "proof/SSReady.lean").read_text(encoding="utf-8"), log)
        lean = decode(run(*cmd, "tests/performance/ReadyGrid.lean", LEAN_PATH=tmp), 11)
    result = {"version": 1, "inputs": hashes, "model": "SSReady",
              "differential_grid": compare(rust, lean), "negative_controls": check_controls(rust, lean),
              "transitive_axioms": dependencies, "rust_state_transitions": 150000,
              "formal_implementation_correspondence": False, "hardware_wcet": False}
    if hashes != {s: digest((ROOT / s).read_bytes()) for s in FILES}:
        raise ValueError("inputs changed during comparison")
    if args.check:
        if result != json.loads(REPORT.read_bytes()):
            raise SystemExit("ready selector evidence changed")
    else:
        REPORT.parent.mkdir(exist_ok=True, parents=True)
        REPORT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"PASS {len(dependencies)} Lean theorems, 4096 paired decisions, 32 winners, 12 controls, 150000 state transitions")


if __name__ == "__main__":
    main()
