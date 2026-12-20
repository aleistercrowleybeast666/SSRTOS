"""Compare Lean's accepted RAM plans against real Attributes::reserve_stack calls."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PROOF = HERE / "SSRam.lean"
PROBE = HERE / "ram_model.rs"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*command):
    process = subprocess.run(command, capture_output=True, timeout=150)
    if process.returncode:
        raise RuntimeError((process.stdout + process.stderr).decode("utf-8", "replace")[-2000:])
    return process.stdout.decode("utf-8")


def inputs():
    for power in range(10, 18):
        size = 1 << power
        for count in (512, 544, 1024, 2048, 4096):
            top = size
            while top >= count + 32:
                reset = size if top == size else 0
                low = top - count
                # Errors do not change the frontier. Follow by a valid reservation.
                for address, n in ((top, 0), (top - 32, 32), (low + 1, count - 1),
                                   (low - 32, count), (low + 32, count), (size, count),
                                   (0, top), (0, 0xffffffff), (low, count)):
                    yield reset, address, n
                    reset = 0
                top = low
            yield (size if top == size else 0), 0, top
        yield size, 32, size - 32
        yield 0, 0, 512


def rows(output, actions):
    values = [tuple(map(int, line.split()[1:])) for line in output.splitlines() if line.startswith("RAM ")]
    previous = 0
    for action, row in zip(actions, values, strict=True):
        require(len(row) == 6 and row[:3] == action, "input mismatch")
        reset, low, count, old, ok, top = row
        require(old == (reset or previous) and ok in (0, 1), "lost frontier")
        if ok:
            require(32 <= low == top and top + count == old and top % 32 == count % 32 == 0
                    and count >= 512, "invalid reservation")
        else:
            require(top == old, "failed reservation changed wipe boundary")
        previous = top
    return values


def ledger(text):
    names = re.findall(r"^theorem (\w+)", PROOF.read_text(encoding="utf8"), re.MULTILINE)
    items = re.findall(r"'SS\.Ram\.(\w+)' (?:depends on axioms: \[([^\]]*)\]|"
                       r"does not depend on any axioms)", text)
    require(len(names) == len(items) and sorted(names) == sorted(k for k, _ in items)
            and {"wholeRam", "noOldByte", "untouchedOutside"} <= set(names), "proof audit incomplete")
    for name, axioms in items:
        require({a.strip() for a in axioms.split(",") if a.strip()}
                <= {"propext", "Classical.choice", "Quot.sound"}, "unexpected axiom for " + name)
    return names


def execute():
    actions = list(inputs())
    with tempfile.TemporaryDirectory(prefix="ss-ram-") as d:
        path = Path(d)
        trace = path / "rows.txt"
        trace.write_text("".join("%d %d %d\n" % a for a in actions), encoding="ascii", newline="\n")
        lean = run("lean", "-DwarningAsError=true", "--run", PROOF, trace)
        names = ledger(lean)
        expected = rows(lean, actions)
        compiler = ["rustc", "--edition=2021", "-Dwarnings", "-Copt-level=0", "-Clto=no", "-L", path]
        core = path / "libss_core.rlib"
        arm = path / "libss_arm.rlib"
        exe = path / ("ram.exe" if os.name == "nt" else "ram")
        run(*compiler, "--crate-name=ss_core", "--crate-type=lib", ROOT / "core/src/lib.rs", "-o", core)
        link = ["--extern", "ss_core=" + str(core)]
        run(*compiler, "--crate-name=ss_arm", "--crate-type=lib", ROOT / "arch/arm/lib.rs", *link, "-o", arm)
        run(*compiler, PROBE, *link, "--extern", "ss_arm=" + str(arm), "-o", exe)
        for target in ("M4", "M7"):
            actual = rows(run(exe, trace, target), actions)
            require(actual == expected, "Lean / Rust mismatch " + target)
        for column in range(6):
            bad = list(expected[0])
            bad[column] += 1
            try:
                rows("RAM " + " ".join(map(str, bad)), actions[:1])
            except ValueError:
                continue
            raise ValueError("mutation accepted " + str(column))
    sources = {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest()
               for p in (PROOF, PROBE, Path(__file__).resolve(), ROOT / "core/src/lib.rs",
                         ROOT / "arch/arm/regions.rs")}
    return dict(status="PASS", lean=run("lean", "--version").strip(), rust=run("rustc", "-V").strip(),
                theorems=names, rows=len(expected), fields=6, mutations=6, accepted=sum(a[4] for a in expected),
                rejected=sum(1 - a[4] for a in expected), host_profiles=["M4", "M7"], sources=sources,
                trace=sha256(json.dumps(expected, separators=(",", ":")).encode()).hexdigest(),
                hardware="N/A", machine_code_proof="UNKNOWN")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    options = parser.parse_args()
    report = execute()
    if options.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("PASS", report["rows"], "RAM reservations per host profile")
