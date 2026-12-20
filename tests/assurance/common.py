"""Shared, offline evidence conventions. Digests are identifiers, not signatures."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "tests/assurance/results"
LOCAL = ROOT / "target/assurance"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(*args, cwd=ROOT, env=None, timeout=180):
    proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=timeout)
    if proc.returncode:
        sys.stderr.buffer.write((proc.stdout + proc.stderr)[-2500:])
        raise RuntimeError(f"{args[0]} returned {proc.returncode}")
    return proc.stdout.decode("utf-8").replace("\r\n", "\n")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprints(paths):
    result = {}
    for name in paths:
        file = ROOT / name
        require(file.resolve(strict=True) == file.absolute(), f"redirected input {name}")
        result[file.relative_to(ROOT).as_posix()] = sha(file.read_bytes())
    return dict(sorted(result.items()))


def save(name, data, check=False):
    path = RESULTS / name
    payload = (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    if check:
        require(path.read_bytes() == payload, f"evidence drift in {name}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    print("CHECK" if check else "WRITE", path.relative_to(ROOT), sha(payload)[:16])


def rust_environment():
    env = os.environ.copy()
    for key in ("RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS", "RUSTC_WRAPPER",
                "RUSTC_WORKSPACE_WRAPPER", "RUSTUP_TOOLCHAIN"):
        require(not env.get(key), f"unset {key} before replay")
    return env
