"""Repeat selected local R1 checks or just failures. Never executes commands supplied by a log."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
CORE = HERE / "check-cortex-m.py"
EXTRA = HERE / "check-runtime.py"
RUNNER = runpy.run_path(str(CORE))
GROUPS = {**RUNNER["GROUPS"], **runpy.run_path(str(EXTRA))["GROUPS"]}


def select(rows, requested):
    if len(requested) != len(set(requested)):
        raise ValueError("duplicate command selection")
    previous = {r["command"]: r for r in rows}
    if len(previous) != len(rows) or set(requested) - previous.keys():
        raise ValueError("missing or ambiguous prior attempt")
    names = set(requested) or {c for c, r in previous.items() if r["status"] != "PASS"}
    todo = [(group, c) for group, commands in GROUPS.items() for c in commands if c in names]
    if not todo or len(todo) != len(names) or any(previous[c]["group"] != group for group, c in todo):
        raise ValueError("select one or more known local check commands")
    return todo


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("previous", type=Path, help="directory containing checks.json")
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--command", action="append", default=[], help="exact listed command, defaults to non-PASS")
    ap.add_argument("--list", action="store_true")
    opts = ap.parse_args()
    if not __debug__:
        ap.error("enable assertions")
    attempts = json.loads((opts.previous / "checks.json").read_bytes())
    todo = select(attempts["checks"], opts.command)
    if opts.list:
        for group, command in todo:
            print(group, command)
        return
    folder = opts.output.resolve()
    folder.mkdir(exist_ok=False, parents=True)
    summary = dict(schema=1, git=RUNNER["revision"](), board_execution=False, checks=[],
                   runner=sha256(CORE.read_bytes()).hexdigest(), extension=sha256(EXTRA.read_bytes()).hexdigest(),
                   retry=sha256(Path(__file__).read_bytes()).hexdigest())
    for group, command in todo:
        row = RUNNER["run"](command, folder)
        summary["checks"].append(dict(group=group, **row))
        (folder / "checks.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                            encoding="utf-8", newline="\n")
    if any(r["status"] != "PASS" for r in summary["checks"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
