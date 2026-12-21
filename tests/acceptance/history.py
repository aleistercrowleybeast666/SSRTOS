"""Check immutable A26 data and, on request, replay it in its original Git tree."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
REVISION = "6c06dda98416a859b23cc9f8571f8c92f25f0120"
FIRMWARE = "5029f77316910748582f123424f0b057c916ec16"
INDEX = Path("tests/assurance/results/index.json")
INDEX_SHA = "c8078b4b52fc3a919b0b3aca921e6c8aa5d8ddd6bfad6842c9aa96d3d918e67b"
RESULTS = ("tests/assurance/results/", "tests/performance/results/", "tests/hardware/results/")


def require(value, msg):
    if not value:
        raise ValueError(msg)


def archived_data(root):
    raw = (root / INDEX).read_bytes()
    require(sha256(raw).hexdigest() == INDEX_SHA, "A26 index changed")
    data = json.loads(raw)
    require(data["revision"]["firmware_inputs"] == FIRMWARE and not data["approved"]
            and not data["automatic_credit"] and not data["hardware_wcet_proven"], "inconsistent A26 scope")
    kept = {path: digest for path, digest in data["files"].items() if path.startswith(RESULTS)}
    for path, digest in kept.items():
        require(sha256((root / path).read_bytes()).hexdigest() == digest, "changed A26 data: " + path)
    require(len(kept) == 185, "missing archived evidence")
    print(f"PASS A26 index and {len(kept)} archived result files. No transfer to current sources.", flush=True)


def snapshot(revision, commands):
    # Use the actual published checker and its original source tree together.
    # No checkout, downloads, hardware access or regeneration of archived data.
    raw = subprocess.check_output(["git", "archive", "--format=tar", revision], cwd=ROOT)
    with tempfile.TemporaryDirectory(prefix="ss-archive-") as tmp:
        work = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            require(all(m.isdir() or m.isfile() for m in archive), "unexpected link in archive")
            archive.extractall(work, filter="data")
        archived_data(work)
        for cmd in commands:
            subprocess.run([sys.executable, *cmd], cwd=work, check=True)


def full():
    snapshot(REVISION, [("tests/assurance/check.py", "--check")])
    print(f"PASS A26 source replay at {REVISION}, firmware inputs {FIRMWARE}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="needs the pinned historical Git commit")
    parser.add_argument("--previous", action="store_true", help="replay original matrices and inputs in 7505178")
    args = parser.parse_args()
    archived_data(ROOT)
    if args.full:
        full()
    if args.previous:
        from scope import PIN
        snapshot(PIN, [("tests/acceptance/report.py", "--check"), ("tests/host/report_checks.py",)])
        print("PASS historical replay", PIN, "no evidence transfer")
