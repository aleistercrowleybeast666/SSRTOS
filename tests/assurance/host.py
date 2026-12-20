"""Run the locked host regression on the current sources. Does not start a probe."""
import argparse
from collections import Counter
import re
import sys

from common import ROOT, fingerprints, require, run, rust_environment, save, sha

RUST = [
    ["cargo", "fmt", "--all", "--", "--check"],
    ["cargo", "clippy", "--locked", "--offline", "--workspace", "--all-targets", "--all-features",
     "--", "-D", "warnings"],
    ["cargo", "build", "--locked", "--offline", "-p", "ss-cli", "-p", "ss-verify"],
    ["cargo", "test", "--locked", "--offline", "--workspace", "--all-features"],
]
PYTHON = [
    ["tests/host/guard_profiles.py"],
    ["tests/host/bench.py"],
    ["tests/performance/board_report.py", "--check"],
    ["tests/performance/trace_report.py", "--check"],
    ["tests/performance/example_report.py", "--check"],
    ["tests/performance/latency_report.py", "--check"],
    ["tests/performance/jobs_hardware.py", "--check"],
    ["tests/performance/endurance.py", "--check"],
]


def identity():
    items = run("git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                "--", "tests/hardware", "tests/host", "tests/performance", "tests/assurance",
                "Cargo.toml", "Cargo.lock").split("\0")
    return fingerprints(p for p in items if p and (p.endswith(".py") or p.startswith("Cargo."))
                        and (not p.startswith("tests/assurance") or p.split("/")[-1] in ("common.py","host.py")))


def main(check):
    require(__debug__, "Python assertions are required")
    env = rust_environment()
    env.pop("PYTHONOPTIMIZE", None)
    env.pop("SSRTOS_CLI", None)
    env["SSRTOS_SDK"] = str(ROOT)
    env["CARGO_NET_OFFLINE"] = "true"
    initial = identity()
    for command in RUST:
        print("RUN", *command, flush=True)
        output = run(*command, env=env, timeout=420)
    groups = re.findall(r"^test result: ok\. (\d+) passed; 0 failed; (\d+) ignored; "
                        r"0 measured; (\d+) filtered out;", output, re.M)
    names = re.findall(r"^test (.+?) \.\.\. ok$", output, re.M)
    require(groups and len(names) == sum(int(n) for n, _, _ in groups) and
            all(int(i) == int(f) == 0 for _, i, f in groups), "incomplete host tests")
    print("PASS", len(names), "host tests", flush=True)
    programs = {}
    for command in PYTHON:
        text = run(sys.executable, *command, env=env, timeout=240)
        lines = [s for s in text.splitlines() if s.startswith("PASS")]
        require(lines and not any("FAIL" in s for s in lines), "missing successful output " + command[0])
        print(lines[-1], flush=True)
        programs[" ".join(command)] = lines
    require(initial == identity(), "source changes during validation")
    save("host.json", {"scope": "host build and tests; archived lab replay without flashing",
                       "rustc": run("rustc", "--version").strip(),
                       "commands": RUST, "python": programs, "inputs": initial,
                       "passed": len(names), "failed": 0, "ignored": 0, "filtered": 0,
                       "test_names_sha256": sha("\n".join(sorted(names)).encode()),
                       "tests": dict(sorted(Counter(names).items()))}, check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)
