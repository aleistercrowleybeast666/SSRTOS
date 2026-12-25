"""Fresh host checks for changes to build selection, drivers, service linkage and authorization."""
import argparse
from pathlib import Path
import runpy
import alpha_support as c
from alpha_support import require
import host_evidence as h

DATA = c.RECORDS / "host-current.json"
CURRENT = c.RECORDS / "host32.json"
GROUPS = ("rust", "interface", "link", "incremental")
COMMANDS = {
    "rust": h.GROUPS["rust"] + ["cargo fmt --all -- --check"],
    "interface": ["tests/host/service_policy.py", "tests/host/record_ports.py", "tests/host/rust_sdk.py",
                  "tests/host/editor.py", "tests/host/demo_io.py", "tests/host/device_grants.py --matrix"],
    "link": ["tests/host/service_matrix.py", "tests/host/service_io.py --integration",
             "tests/host/loaded_control.py"],
    "incremental": ["tests/host/scopes.py", "tests/host/incremental.py"],
}


def run(root, groups):
    root.mkdir(parents=True, exist_ok=False)
    runner = runpy.run_path(str(h.RUNNER))
    commands = {cmd: name for name in groups for cmd in COMMANDS[name]}
    batch = dict(schema=1, runner=c.digest(h.RUNNER), git=runner["revision"](), sdk=c.identity(c.lineage.current()),
                 board_execution=False, checks=[])
    for command, group in commands.items():
        row = runner["run"](command, root)
        batch["checks"].append(dict(group=group, **row))
        c.write_new(root / f"step-{len(batch['checks'])}.json", row)
    c.write_new(root / "checks.json", batch)
    if any(item["status"] != "PASS" for item in batch["checks"]):
        raise SystemExit("partial or failed checks")


def check(batches, *, fresh=False):
    sdk = c.lineage.current() if fresh else c.lineage.campaign()
    commands = {cmd: group for group, items in COMMANDS.items() for cmd in items}
    require(commands.keys() <= h.REQUIRED.keys() | h.DEVICE_COMMANDS.keys() and set(groups(batches)) == set(GROUPS)
            and all(r["sdk"] == c.identity(sdk) for r in batches), "changed host checks")
    rows = h.check_checks(batches, commands=commands)
    require(all(item["status"] == "PASS" for item in rows.values()), "unresolved failures")
    print("PASS", len(rows), "affected checks,", rows[COMMANDS["rust"][0]]["rust_tests"], "Rust")
    return rows


def groups(batches):
    return [x["group"] for batch in batches for x in batch["checks"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--groups", nargs="+", choices=GROUPS, default=GROUPS)
    parser.add_argument("--collect", nargs="+", type=Path)
    opts = parser.parse_args()
    require(not (opts.run and opts.collect) and __debug__, "choose one action, keep assertions enabled")
    if opts.run:
        run(opts.run, opts.groups)
    elif opts.collect:
        records = [c.read(p / "checks.json") for p in opts.collect]
        check(records, fresh=True)
        c.write_new(CURRENT, records)
    else:
        check(c.read(DATA))
        check(c.read(CURRENT), fresh=True)
