"""Replay selected ARM instruction checks on the Alpha reference images."""
import argparse
from pathlib import Path
import alpha_support as c
from alpha_support import require, identity
import alpha_delta as delta
import protected_elf as elf
import retest

ARCHIVE = c.RECORDS / "objects.json"


def scan(root, data):
    result = dict(schema="ssrtos-arm-objects-v1", revision=data["revision"],
                  inputs=elf.fingerprints(elf.SOURCES), firmware=identity(data),
                  disassembler=elf.run("arm-none-eabi-objdump", "--version").splitlines()[0],
                  runs={}, controls={})
    calls = elf.system_calls()
    for key, row in sorted(data["runs"].items()):
        if row["mode"] != "Protected":
            continue
        test = key.split("-", 1)[1] in ("quota", "lifecycle", "quota-pll")
        report, count = elf.analyze(root, key, data, row, calls, test, project=root / key)
        result["runs"][key] = report
        if count:
            result["controls"][key] = count
    return result


def check(result):
    data, matches = retest.full_set()
    elf.check(data, result, matches, current=True)
    rows = list(result["runs"].values())
    print("PASS Alpha Protected", len(rows), "apps", sum(len(row["apps"]) for row in rows),
          "threads", sum(row["threads"] for row in rows), "instructions", sum(row["instructions"] for row in rows),
          "controls", sum(result["controls"].values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan", type=Path)
    parser.add_argument("--stage", type=Path, help="local, unapproved candidate, requires --scan")
    args = parser.parse_args()
    if args.scan:
        report = scan(args.scan.resolve(), delta.load()[0])
        if args.stage:
            c.write_new(args.stage, report)
        else:
            check(report)
            require(report == c.read(ARCHIVE), "different Alpha object scan")
    else:
        require(not args.stage, "missing scan")
        check(c.read(ARCHIVE))
