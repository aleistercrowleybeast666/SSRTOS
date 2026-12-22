"""Accelerate counters only in temporary host test crates. No new firmware ABI."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import alpha_support as c
from alpha_support import require

SOURCE = c.HERE / "boundary"
DATA = c.RECORDS / "boundary.json"
STRESS = dict(sleep_deadline_intersections=64 * 4, periodic_window_steps=24 * 144,
              resets_per_optimization=65536, exhausted_pairs=4096, critical_dispatches=4096 * 4,
              scheduled_steps=5 * 4096 * 16, demands_per_frame=[0, 5, 15, 16, 21], frame_ticks=16,
              overload_backlog=4096 * 5)


def run(*args):
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=90)
    require(not p.returncode, p.stdout[-1400:] + p.stderr[-1200:])
    return p.stdout


def copy_tree(base):
    for crate, dest, fragment in (("app", "lib", "life"), ("app", "ports", "ports"), ("driver", "lib", "ticket")):
        src = base / crate
        if not src.exists():
            shutil.copytree(c.ROOT / crate / "src", src)
        with (src / (dest + ".rs")).open("ab") as f:
            f.write(b"\n#[cfg(test)]\nmod alpha_boundary {\n")
            f.write((SOURCE / (fragment + ".rs")).read_bytes())
            f.write(b"\n}\n")


def trial(tmp, opt):
    tmp.mkdir()
    copy_tree(tmp)
    base = ["rustc", "--edition=2021", "-Coverflow-checks=yes", "-Copt-level=" + str(opt),
            "-Dwarnings", "-L", tmp]
    for dependency in ("core", "kernel"):
        name = "ss_" + dependency
        run(*base, "--crate-name", name, "--crate-type=rlib", c.ROOT / dependency / "src/lib.rs",
            "--out-dir", tmp)
        base.extend(["--extern", name + "=" + str(tmp / ("lib" + name + ".rlib"))])
    names = []
    for case in ("app", "driver", "calendar"):
        path = SOURCE / "calendar.rs" if case == "calendar" else tmp / case / "lib.rs"
        binary = tmp / (case + ".exe")
        run(*base, "--test", "--crate-name", "boundary_" + case, path, "-o", binary)
        output = run(binary, "alpha_", "--test-threads=1")
        names.extend(re.findall(r"^test (.+?) \.\.\. ok$", output, re.M))
    require(len(set(names)) == len(names) == 8, "wrong case set " + str(names))
    return sorted(names)


def stamp():
    return dict(sdk=c.identity(c.lineage.current()), inputs={p.name: c.digest(p) for p in
                [Path(__file__), *sorted(SOURCE.glob("*.rs"))]}, claims=STRESS)


def collect():
    with tempfile.TemporaryDirectory() as folder:
        first = trial(Path(folder) / "O0", 0)
        second = trial(Path(folder) / "O2", 2)
    require(first == second, "configuration drift")
    return dict(**stamp(), compiler=run("rustc", "-V").strip(), tests=first,
                profiles=["O0+overflow-checks", "O2+overflow-checks"])


def check(data):
    require(data == dict(**stamp(), tests=data["tests"], compiler="rustc 1.90.0 (1159e78c4 2025-09-14)",
                         profiles=["O0+overflow-checks", "O2+overflow-checks"])
            and len(set(data["tests"])) == 8 and all("alpha_" in n for n in data["tests"]),
            "counter evidence drift")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    require(not (args.check and args.save), "save requires execution")
    result = c.read(DATA) if args.check else collect()
    check(result)
    if args.save:
        c.write_new(DATA, result)
    else:
        require(result == c.read(DATA), "counter retest changed")
    print("PASS", len(result["tests"]), "host boundary cases x 2", "saved data" if args.check else "live")
