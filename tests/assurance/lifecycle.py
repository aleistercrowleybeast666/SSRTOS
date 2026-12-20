"""Replay Lean and Rust on identical finite inputs. No code-generation claim."""
import argparse
import re
from common import LOCAL, ROOT, fingerprints, require, run, rust_environment, save, sha

PROOF = ROOT / "proof"
MODULE = PROOF / "SSAssurance.lean"


def validate_axioms(output, source):
    names = set(re.findall(r"^theorem (\w+)", source, re.M))
    records = re.findall(r"'SS\.Assurance\.(\w+)' (?:depends on axioms: \[([^\]]*)\]|does not depend on any axioms)", output)
    require(names and len(records) == len(names) and {n for n, _ in records} == names,
            "incomplete theorem ledger")
    result = {}
    for name, raw in records:
        axioms = sorted(token.strip() for token in raw.split(",") if token.strip())
        require(set(axioms) <= {"propext", "Classical.choice", "Quot.sound"}, name)
        result[name] = axioms
    return result


def trace(output):
    seen = {}
    for line in output.splitlines():
        if not line.startswith(("LIFE ", "RETRY ")):
            continue
        kind, *values = line.split()
        indexes = 3 if kind == "LIFE" else 2
        values = tuple(map(int, values))
        key = (kind, *values[:indexes])
        require(key not in seen and len(values) == 2 * indexes - 1, f"malformed row {key}")
        seen[key] = values[indexes:]
    require(len(seen) == 480 + 65792, "missing rows")
    for p in range(6):
        for a in range(5):
            for mask in range(16):
                require(("LIFE", p, a, mask) in seen, "missing transition")
    for limit in range(256):
        for prior in range(257):
            require(seen["RETRY", limit, prior] == (int(prior < limit),), "retry mismatch")
    return seen


def main(check):
    env = rust_environment()
    run("lake", "build", "SSAssurance", cwd=PROOF)
    ledger = validate_axioms(run("lake", "env", "lean", "-DwarningAsError=true", MODULE, cwd=PROOF),
                             MODULE.read_text(encoding="utf-8"))
    expected = trace(run("lake", "env", "lean", "-DwarningAsError=true", "--run",
                         ROOT / "tests/assurance/LifecycleRows.lean", cwd=PROOF))
    env["SS_ASSURANCE_ROWS"] = "1"
    rust = run("cargo", "test", "--offline", "--locked", "-p", "ss-app", "--test", "assurance",
               "--", "--nocapture", "--test-threads=1", env=env)
    require("2 passed; 0 failed" in rust, "incomplete Rust test run")
    actual = trace(rust)
    for key, values in expected.items():
        require(actual[key] == values, f"mismatch {key}")
    rows = "".join(" ".join(map(str, (*k, *v))) + "\n" for k, v in sorted(expected.items())).encode()
    LOCAL.mkdir(parents=True, exist_ok=True)
    (LOCAL / "lifecycle.tsv").write_bytes(rows.replace(b" ", b"\t"))
    save("lifecycle.json", {
        "scope": "Lean model and public Rust API, no target instructions or hardware hazards",
        "axioms": ledger, "lean": run("lean", "--version", cwd=PROOF).strip(),
        "rustc": run("rustc", "--version").strip(), "transitions": 480, "retry_pairs": 65792,
        "trace_sha256": sha(rows.replace(b" ", b"\t")), "identical": True,
        "inputs": fingerprints(["proof/SSAssurance.lean", "proof/SSProof.lean", "proof/lean-toolchain",
                                "app/src/lib.rs", "app/tests/assurance.rs", "tests/assurance/common.py",
                                "tests/assurance/LifecycleRows.lean", "tests/assurance/lifecycle.py"]),
    }, check)
    print(f"PASS {len(ledger)} theorems, 480 transitions, 65792 retry pairs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)
