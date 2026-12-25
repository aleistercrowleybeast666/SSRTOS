"""Check the repository's common kernel / port boundary without target execution."""
import argparse
from hashlib import sha256
from importlib.metadata import version, PackageNotFoundError
import json
from pathlib import Path
import subprocess
import sys

from port_static import REFERENCES, abi, cross, digest, source, timer, types


ROOT = Path(__file__).resolve().parents[1]
EXIT = {"PASS": 0, "FAIL": 1, "UNKNOWN": 2}


def checker_id():
    script = Path(__file__).resolve()
    check = sha256()
    for path in [script, *sorted((script.parent / "port_static").glob("*.py"))]:
        check.update(path.name.encode() + b"\0" + sha256(path.read_bytes()).digest())
    return check.hexdigest()


def run(rows, name, fn, *args):
    try:
        evidence = fn(*args)
    except (ImportError, PackageNotFoundError, subprocess.TimeoutExpired) as exc:
        rows[name] = {"status": "UNKNOWN", "reason": str(exc)}
    except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
        rows[name] = {"status": "FAIL", "reason": str(exc)}
    else:
        rows[name] = {"status": "PASS", "evidence": evidence}


def sources(root, rows):
    run(rows, "svc_names", abi.check, root)
    try:
        trees = source.Trees(root)
    except ImportError:
        rows["rust"] = {"status": "UNKNOWN", "reason": "install tests/assurance/requirements.txt"}
        return
    run(rows, "syntax", trees.syntax)
    for name, fn in [("boundary", source.boundary), ("profiles", source.profiles), ("flags", source.build_flags),
                     ("exports", source.exports), ("dispatch", source.dispatch), ("transactions", source.transactions), ("tim5", timer.check)]:
        run(rows, name, fn, trees)


def links(root, rows):
    if not cross.available():
        rows["cross"] = {"status": "UNKNOWN", "reason": "GNU Arm Embedded tools not found"}
        return
    run(rows, "thumb_veneers", cross.veneers, root)
    for mcu, ref in {**REFERENCES,**cross.DERIVED}.items():
        run(rows, mcu + "/Standard", cross.fixture, root, mcu)
        if ref.protected:
            run(rows, mcu + "/Protected", cross.fixture, root, mcu, True)
            run(rows, mcu + "/Protected+trace", cross.fixture, root, mcu, True, True)
        else:
            rows[mcu + "/Protected"] = {"status": "N/A", "reason": "no Protected adapter"}


def tools(root, use_arm):
    result = {"python": sys.version.split()[0]}
    for package in ("tree-sitter", "tree-sitter-rust"):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = None
    if use_arm and cross.available():
        for name in cross.TOOLS:
            result[name] = cross.run(root, name, "--version").splitlines()[0]
    return result


def report(root, use_arm, use_rust=False):
    rows = {}
    run(rows, "inputs", digest, root)
    run(rows, "checker", checker_id)
    run(rows, "tools", tools, root, use_arm)
    sources(root, rows)
    if use_rust:
        for target in sorted({ref.target for ref in REFERENCES.values()}):
            run(rows, target, types.check, root, target)
    else:
        rows["rust_types"] = {"status": "N/A", "reason": "not requested"}
    if use_arm:
        links(root, rows)
    else:
        rows["cross"] = {"status": "N/A", "reason": "not requested"}
    try:
        if digest(root) != rows["inputs"].get("evidence") or checker_id() != rows["checker"].get("evidence"):
            rows["identity"] = {"status": "FAIL", "reason": "source or checker changed while checking"}
    except OSError as exc:
        rows["identity"] = {"status": "FAIL", "reason": str(exc)}
    statuses = {value["status"] for value in rows.values()}
    status = next(s for s in ("FAIL", "UNKNOWN", "PASS") if s in statuses)
    return {"schema": "ssrtos.port.static.v1", "scope": "source" + ("+types" if use_rust else "") + ("+assembly" if use_arm else ""),
            "status": status, "checks": rows, "hardware_status": "UNKNOWN",
            "lean_execution": "N/A", "firmware_execution": "N/A"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cross", action="store_true", help="link and inspect non-runnable GNU Arm fixtures")
    parser.add_argument("--rust", action="store_true", help="type-check no_std libraries with local Rust targets")
    parser.add_argument("--json", action="store_true", help="emit deterministic JSON on stdout")
    args = parser.parse_args()
    result = report(ROOT, args.cross, args.rust)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        for key, row in result["checks"].items():
            print(row["status"], key, row.get("reason", row.get("evidence", "")))
        print(result["status"], result["scope"], "hardware UNKNOWN, firmware and Lean execution N/A")
    return EXIT[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
