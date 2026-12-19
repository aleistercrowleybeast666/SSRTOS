"""Wall-clock cost of Lean modeling and a generated configuration certificate."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]


def measure(path, repeat):
    def digest():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    initial = digest()
    durations = []
    for _ in range(repeat):
        start = time.perf_counter_ns()
        result = subprocess.run(["lean", "-t0", "-DwarningAsError=true", "-j2", path.name],
                                cwd=path.parent, capture_output=True, timeout=300)
        elapsed = (time.perf_counter_ns() - start) / 1e9
        if result.returncode or initial != digest():
            raise SystemExit((result.stdout + result.stderr).decode("utf-8", "replace")[-1200:])
        durations.append(round(elapsed, 4))
        print(path.name, durations[-1], "s", flush=True)
    return {"file": path.name, "sha256": initial, "elapsed_s": durations,
            "median_s": statistics.median(durations), "max_s": max(durations)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="*", type=Path)
    parser.add_argument("--repeat", default=3, type=int)
    parser.add_argument("--output", type=Path, default=ROOT / "target/acceptance/lean-timing.json")
    args = parser.parse_args()
    if not 1 <= args.repeat <= 20:
        raise SystemExit("repeat must be in 1..20")
    paths = args.sources or [ROOT / "proof/SSProof.lean", ROOT / "examples/protected_timing/.ss/simulation/Evidence.lean"]
    data = {"lean": subprocess.check_output(["lean", "--version"], text=True).strip(),
            "host_threads": os.cpu_count(), "lean_jobs": 2,
            "scope": "Fresh processes, warm file caches possible. Includes imports, excludes CLI, firmware build and GDB.",
            "results": [measure(path.resolve(strict=True), args.repeat) for path in paths]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(args.output)


if __name__ == "__main__":
    main()
