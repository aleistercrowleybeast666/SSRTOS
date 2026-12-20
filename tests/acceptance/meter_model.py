"""Replay the same finite traces through Lean and Rust, without hardware.

Run from a configured SDK shell with Python 3.11+, Lean and Cargo. Use
--json to capture source identifiers and a trace digest on stdout. No target
timing, dispatch latency or machine-code correspondence is inferred.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
PROOF = ROOT / "proof/SSMeter.lean"
MASK = (1 << 32) - 1
UNITS = (1, 2, 3, 7, 64, 1_000, 16_000, (1 << 24) - 1, 1 << 24)
FIELDS = ("op", "a", "b", "status", "eligible", "grant0", "grant1") + tuple(
    f"{name}.{field}" for name in ("thread0", "thread1", "app")
    for field in ("remaining", "used", "exhaustions", "counts", "partial", "peak", "intervals")
)


def require(valid, reason):
    if not valid:
        raise ValueError(reason)


def inputs():
    """0/1 charge, 2 tick, 3 reactivate, 4 initialize, 5 bad ID, 6/7 debit on exit."""
    for unit in UNITS:
        yield 4, 0, unit
        yield 5, 0, 1
        yield 0, 1, 0
        yield 1, MASK, (1 << 31) - 1
        yield 0, 99, 99
        yield 6, MASK, unit - 1
        yield 7, 0, 2 * unit
        yield 3, 0, 0
        yield 0, 0, 0
        for _ in range(5):
            yield 2, 0, 0
        yield 1, 0, 2 * unit
        yield 1, 0, 1
        yield 4, 0, unit
        yield 1, 0, unit
        yield 0, 0, 2 * unit
        yield 4, 0, unit
        yield 0, MASK, (1 << 31) - 2
        yield 4, 0, unit
        # The three countdowns meet after 105 ticks. Include non-integral
        # slices across staggered refills, late samples and counter wraps.
        seed = unit
        for tick in range(105):
            for _ in range(1 + tick % 4):
                seed = (1_664_525 * seed + 1_013_904_223) & MASK
                op = ((seed >> 12) & 1) + (6 if seed % 5 == 0 else 0)
                dt = seed % (unit + 1)
                start = MASK - dt // 2 if seed & 1 else seed
                yield op, start, (start + dt) & MASK
            if tick % 8 == 2:
                yield 3, (tick // 8) & 1, 0
            yield 2, 0, 0
        yield 0, 0, 1
        yield 1, 0, 1


def run(*args, env=None, cwd=ROOT):
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=180)
    if result.returncode:
        detail = (result.stdout + result.stderr)[-4096:].decode("utf-8", "replace")
        raise RuntimeError(f"{args[0]} exited {result.returncode}\n{detail}")
    return result.stdout.decode("utf-8")


def ledger(output):
    source = PROOF.read_text(encoding="utf-8")
    names = set(re.findall(r"^theorem (\w+)", source, re.M))
    require({"appConservation", "threadIntervalBound", "appIntervalBound", "counterWrap",
             "intervalDebit", "replenish", "noRefill", "peakBound", "replenishedSupply"} <= names, "missing theorem")
    entries = re.findall(r"'SS\.Meter\.(\w+)' (?:depends on axioms: \[([^\]]*)\]|"
                         r"does not depend on any axioms)", output)
    require(len(names) == len(entries) and names == {n for n, _ in entries}, "incomplete ledger")
    result = {}
    for name, text in entries:
        axioms = sorted(word.strip() for word in text.split(",") if word.strip())
        require(set(axioms) <= {"propext", "Quot.sound", "Classical.choice"}, f"axiom in {name}")
        result[name] = axioms
    return result


def parse(output, actions):
    rows = [tuple(map(int, line.split()[1:])) for line in output.splitlines()
            if line.startswith("METER ")]
    require(len(rows) == len(actions), f"expected {len(actions)} rows, received {len(rows)}")
    for i, (row, action) in enumerate(zip(rows, actions)):
        require(len(row) == len(FIELDS) and row[:3] == action, f"bad row {i}")
    return rows


def compare(expected, actual):
    statuses = Counter()
    ticks = unit = 0
    for i, (row, other) in enumerate(zip(expected, actual, strict=True)):
        for key, left, right in zip(FIELDS, row, other, strict=True):
            require(left == right, f"row {i} {key}, Lean {left}, Rust {right}")
        op, a, b, status, mask, first, second = row[:7]
        statuses[status] += 1
        require(mask == (first > 0) + 2 * (second > 0), f"eligibility {i}")
        c0, c1, owner = row[7:14], row[14:21], row[21:28]
        for j in (3, 6):
            require(owner[j] == c0[j] + c1[j], f"lost service at {i}")
        if op == 4:
            ticks, unit = 0, b
            require((first, second) == (2 * b, 3 * b), f"initial grants {i}")
            continue
        if op == 2:
            ticks += 1
        # Check the ledger with the observed peak only. This trace property
        # says nothing about an unseen interrupt's worst possible delay.
        for account, period, budget in ((c0, 3, 2), (c1, 7, 4), (owner, 5, 3)):
            remaining, _, _, spent, carry, peak, _ = account
            left = max(0, remaining * unit - carry)
            reserve = left + peak if left else 0
            supply = (ticks // period + 1) * (budget * unit + peak)
            require(spent + reserve <= supply, f"supply at {i}")
        before = expected[i - 1]
        if op == 3 or status >= 4:
            require(row[4:] == before[4:], f"unexpected mutation at {i}")
        elif op == 2:
            for offset, period, budget in ((7, 3, 2), (14, 7, 4), (21, 5, 3)):
                prior = list(before[offset:offset + 7])
                if ticks % period == 0:
                    prior[0], prior[4] = budget, 0
                require(row[offset:offset + 7] == tuple(prior), f"refill at {i}")
        else:
            require(owner[3] - before[24] == ((b - a) & MASK), f"debit at {i}")
    require(set(statuses) == set(range(7)), "missing event or error class")
    return dict(sorted(statuses.items()))


def replay():
    lean_version = run("lean", "--version", cwd=PROOF.parent).strip()
    pin = (PROOF.parent / "lean-toolchain").read_text(encoding="utf-8").strip().split(":v")[-1]
    require(f"version {pin}," in lean_version, "use the pinned Lean toolchain")
    actions = list(inputs())
    data = "".join(f"{op} {a} {b}\n" for op, a, b in actions).encode("ascii")
    with TemporaryDirectory(prefix="ss-meter-") as folder:
        file = Path(folder).resolve() / "samples.txt"
        file.write_bytes(data)
        lean = run("lean", "-DwarningAsError=true", "--run", PROOF, file, cwd=PROOF.parent)
        axioms = ledger(lean)
        rows = parse(lean, actions)
        env = dict(os.environ, SS_METER_INPUT=str(file))
        rust = run("cargo", "test", "--offline", "--locked", "-p", "ss-kernel",
                   "--test", "meter_model", "--", "--nocapture", "--test-threads=1", env=env)
        require("2 passed; 0 failed" in rust, "incomplete Rust run")
        statuses = compare(rows, parse(rust, actions))
    material = "".join(" ".join(map(str, row)) + "\n" for row in rows).encode("ascii")
    sources = ("proof/lean-toolchain", "proof/SSMeter.lean", "kernel/src/meter.rs",
               "kernel/src/time.rs", "core/src/lib.rs", "kernel/tests/meter_model.rs",
               "tests/acceptance/meter_model.py", "Cargo.lock")
    return {
        "scope": "finite accounts, two threads and one app, no hardware latency claim",
        "lean": lean_version, "rustc": run("rustc", "--version").strip(), "axioms": axioms,
        "units": UNITS, "rows": len(rows), "statuses": statuses, "identical": True,
        "actions_sha256": sha256(data).hexdigest(), "trace_sha256": sha256(material).hexdigest(),
        "sources": {path: sha256((ROOT / path).read_bytes()).hexdigest() for path in sources},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit compact replay evidence")
    args = parser.parse_args()
    summary = replay()
    if args.json:
        print(json.dumps(summary, sort_keys=True, indent=2))
    else:
        print(f"PASS {len(summary['axioms'])} theorems, {summary['rows']} identical Rust/Lean rows, "
              f"sha256 {summary['trace_sha256']}")
