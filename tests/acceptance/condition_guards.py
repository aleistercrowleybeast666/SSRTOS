"""Bind conditional Lean results to the missed source directions without crediting coverage."""
import argparse
import json
from pathlib import Path
import re
import tempfile

import coverage_kernel
from trace_certificates import describe, lean, ROOT
from replay import require

BASE = Path(__file__).resolve().parent
SAVED = BASE / "validation/condition_guards.json"
MODULE = "tests/acceptance/SSConditions.lean"
METER = "proof/SSMeter.lean"
EXPECTED = {name: ["propext"] + (["Quot.sound"] if name in ("firstFinds", "fastFinds", "chargePositive") else [])
            for name in ("scanFinds", "firstFinds", "fastFinds", "chargePositive", "preserved", "sequence",
                         "deadlinePending")}
MAPPING = {
    "kernel/src/scheduler.rs": [
        [349, 66, "false", "pick != NONE", ["firstFinds", "fastFinds"]],
    ],
    "kernel/src/time.rs": [
        [86, 30, "true", "self.remaining == 0", ["chargePositive"]],
        [394, 34, "false", "!r.complete", ["deadlinePending"]],
    ],
}


def metadata():
    cov = json.loads(coverage_kernel.SAVED.read_bytes())
    coverage_kernel.validate(cov)
    for name, record in cov["files"].items():
        expected = MAPPING.get(name, [])
        require(record["missed"] == [e[:3] for e in expected], "new source coverage gap " + name)
        for line, col, _, code, proofs in expected:
            source = (ROOT / name).read_text(encoding="utf8").splitlines()[line - 1].encode()
            require(source[col - 1:].startswith(code.encode()) and set(proofs) <= EXPECTED.keys(),
                    "changed guard or theorem " + name)
    names = [METER, MODULE, "proof/lean-toolchain", "tests/acceptance/trace_certificates.py",
             "tests/acceptance/condition_guards.py", "tests/acceptance/validation/coverage_kernel.json",
             *MAPPING, "kernel/src/meter.rs"]
    return dict(schema=1, sources=describe(names), links=MAPPING, coverage_credit=0)


def prove(folder):
    library, main = ROOT / METER, ROOT / MODULE
    pin = (ROOT / "proof/lean-toolchain").read_text().strip().split(":v")[-1]
    version = lean(folder, "--version").strip()
    require("version " + pin + "," in version, "use the pinned Lean version")
    lean(folder, "--root=" + str(library.parent), "-o", folder / "SSMeter.olean", library)
    result = lean(folder, "--root=" + str(main.parent), main)
    lines = re.findall(r"^'SS\.Conditions\.(\w+)' depends on axioms: \[(.+?)\]$", result, re.M)
    terms = {name: [a.strip() for a in items.split(",")] for name, items in lines}
    require(len(lines) == len(EXPECTED) and terms == EXPECTED, "different proof dependencies")
    return {"axioms": terms, "version": version}


def check(data):
    require({k: v for k, v in data.items() if k not in ("version", "axioms")} == metadata()
            and data["axioms"] == EXPECTED and "version 4.19.0," in data["version"], "stale conditional proof")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--save", type=Path)
    opts = ap.parse_args()
    if not __debug__ or (opts.save and (opts.check or opts.save.exists())):
        ap.error("use a new file and enable assertions")
    if opts.check:
        check(json.loads(SAVED.read_bytes()))
        print("PASS conditional proof metadata, Lean not invoked")
        return
    data = metadata()
    with tempfile.TemporaryDirectory(prefix="ss-condition-") as tmp:
        data.update(prove(Path(tmp)))
    if opts.save:
        with opts.save.open("x", encoding="utf8", newline="\n") as output:
            json.dump(data, output, sort_keys=True, indent=2)
            output.write("\n")
    else:
        require(data == json.loads(SAVED.read_bytes()), "conditional results differ")
    print("PASS", len(EXPECTED), "Lean results for three model conditions, no change in measured coverage")


if __name__ == "__main__":
    main()
