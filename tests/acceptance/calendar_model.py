"""Exercise delayed tick handling with independently implemented Lean and Rust transitions."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
import re
from tempfile import TemporaryDirectory
from pathlib import Path

from meter_model import require, run

ROOT = Path(__file__).resolve().parents[2]
PROOF = ROOT / "proof/SSCalendar.lean"
MASK = (1 << 32) - 1
PERIODS = (1, 2, 7, 16_000, 32_000, 64_000, 128_000, 1 << 24)
NAMES = ("op period counter status coalesced delay ticks phase window eligible misses0 misses1 "
         "step1 step2 step3 step4").split()


def cases():
    for p in PERIODS:
        for start in (0, 97, MASK - 2 * p, MASK):
            yield 0, p, start
            yield 1, 0, start
            yield 1, 0, (start + 2**31) & MASK
            yield 1, p, (start + 2**31 - 1) & MASK
            yield 1, p, (start + 2**31) & MASK
            # One stale notification after a merged tick is legitimate.
            # The host continues after errors solely to test non-mutation.
            for i in range(6):
                for dt in (0, 0, p - 1, 5*p, 5*p - 1, 4*p, 6*p, 8*p, 9*p - 1, 10*p, 11*p):
                    yield 1, p, (start + (11*i)*p + dt) & MASK
            # Exercise all relative offsets of the eleven-tick calendar
            # against the two periodic releases. Vary the reference across wrap.
            yield 0, p, start
            t = 0
            for n in range(84):
                t += (n % 4) + 1
                yield 1, p, (start + t * p + ((n * 173) % p)) & MASK


def trace(text, actions):
    data = [tuple(map(int, row.split()[1:])) for row in text.splitlines() if row.startswith("CLOCK ")]
    require(len(data) == len(actions), f"calendar rows {len(data)} != {len(actions)}")
    for i, (row, action) in enumerate(zip(data, actions, strict=True)):
        require(len(row) == len(NAMES) and row[:3] == action, f"invalid row {i}")
    return data


def compare(expected, actual):
    counts = Counter()
    phases = set()
    for i, (lean, rust) in enumerate(zip(expected, actual, strict=True)):
        for key, a, b in zip(NAMES, lean, rust, strict=True):
            require(a == b, f"step {i} {key} Lean {a} != Rust {b}")
        status = lean[3]
        counts[status] += 1
        steps = status if status <= 4 else 0
        if status != 8:
            prev = expected[i-1]
            require(lean[6] - prev[6] == steps, f"lost or manufactured time at {i}")
            if status > 4:
                require(lean[4:12] == prev[4:12], f"error changed calendar at {i}")
        else:
            require(lean[4:12] == (0, 0, 0, 0, 1, 1, 0, 0), f"bad reset at {i}")
        require(all(v == 0 for v in lean[12+steps:]), f"events after last tick at {i}")
        require(lean[8] in (0, 1, 2) and lean[8] == lean[9], "wrong window")
        for j in range(steps):
            mask, phase = lean[12+j] >> 8, lean[12+j] & 15
            require(phase == (lean[6] - steps + j + 1) % 11 and mask in (0, 1, 2),
                    f"bad intermediate phase at {i}")
            phases.add(phase)
    require(set(counts) == set(range(9)) and phases == set(range(11)), "missing boundary")
    return dict(sorted(counts.items()))


def check_axioms(text):
    names = set(re.findall(r"^theorem (\w+)", PROOF.read_text(encoding="utf8"), re.M))
    require({"boundedAdvance", "residual", "hiddenTurn", "compareRace", "catchUp", "invalidUnchanged",
             "noDoubleEarly", "usableWindow", "windowsDisjoint", "edgeStep", "frameReset",
             "unitEdge", "indexFits", "activeWindow"} <= names, "missing theorem")
    entries = re.findall(r"'SS\.Calendar\.(\w+)' (?:depends on axioms: \[([^\]]*)\]|"
                         r"does not depend on any axioms)", text)
    require(len(names) == len(entries) and names == {key for key, _ in entries}, "theorem ledger mismatch")
    result = {}
    for name, uses in entries:
        axioms = sorted(a.strip() for a in uses.split(",") if a.strip())
        require(set(axioms) <= {"Classical.choice", "Quot.sound", "propext"}, "unexpected axiom " + name)
        result[name] = axioms
    return result


def verify():
    version = run("lean", "--version", cwd=PROOF.parent).strip()
    pin = (PROOF.parent / "lean-toolchain").read_text().strip().split(":v")[-1]
    require(f"version {pin}," in version, "wrong Lean toolchain")
    actions = list(cases())
    source = "".join(f"{op} {p} {t}\n" for op, p, t in actions).encode("ascii")
    with TemporaryDirectory(prefix="ss-calendar-") as temp:
        path = Path(temp).resolve() / "sequence.txt"
        path.write_bytes(source)
        outputs = run("lean", "-DwarningAsError=true", "--run", PROOF, path, cwd=PROOF.parent)
        axioms = check_axioms(outputs)
        model = trace(outputs, actions)
        text = run("cargo", "test", "--locked", "--offline", "-p", "ss-kernel", "--test",
                   "calendar_model", "--", "--nocapture", "--test-threads=1",
                   env=dict(os.environ, SS_CALENDAR_INPUT=str(path), CARGO_INCREMENTAL="0"))
        require("2 passed; 0 failed" in text, "incomplete test")
        actual = trace(text, actions)
        counts = compare(model, actual)
    # Ensure errors do not disappear inside an aggregate. Mutate one field at a time.
    for j in range(3, len(NAMES)):
        changed = list(actual)
        row = list(actual[9])
        row[j] ^= 1
        changed[9] = tuple(row)
        try:
            compare(model, changed)
        except ValueError:
            continue
        raise RuntimeError("differential control accepted " + NAMES[j])
    material = "".join(" ".join(map(str, row)) + "\n" for row in model).encode("ascii")
    files = ["proof/SSCalendar.lean", "kernel/src/time.rs", "kernel/src/meter.rs", "kernel/src/wall.rs",
             "kernel/tests/calendar_model.rs", "tests/acceptance/calendar_model.py",
             "tests/acceptance/meter_model.py", "core/src/lib.rs", "Cargo.lock"]
    return dict(identical=True, lean=version, rustc=run("rustc", "--version").strip(), axioms=axioms,
                periods=PERIODS, fields=NAMES, statuses=counts, rows=len(actual), negative_controls=len(NAMES)-3,
                sources={s: sha256((ROOT / s).read_bytes()).hexdigest() for s in files},
                actions_sha256=sha256(source).hexdigest(), trace_sha256=sha256(material).hexdigest(),
                scope="Wall.due, Meter.tick, two jobs, disjoint windows and gaps. Failures reused for host testing only.",
                hardware="UNKNOWN", physical_latency_bound=None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = verify()
    print(json.dumps(result, sort_keys=True, indent=2) if args.json else
          f"PASS {result['rows']} clock inputs, {len(result['axioms'])} Lean theorems, 13 controls")
