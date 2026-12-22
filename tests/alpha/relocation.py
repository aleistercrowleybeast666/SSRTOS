"""D01. Rebuild two projects in new Unicode roots. No board access."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import alpha_support as c
from alpha_support import require, identity
import alpha_delta
import baseline
import relocate

PAIRS = ("g474rc-timer", "f407ve-quota")
DATA = c.RECORDS / "relocation.json"


def capture(root):
    result = {}
    for name in PAIRS:
        first = (root / name).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="SSRTOS 另一路径 ") as tmp:
            second = Path(tmp).resolve() / name
            shutil.copytree(first, second, ignore=shutil.ignore_patterns(".ss"))
            baseline.command(second, "build")
            pair = relocate.pair(first, second)
            with (second / "unexpected.h").open("x", encoding="utf8") as fp:
                fp.write("#ifndef __UNEXPECTED_H\n#define __UNEXPECTED_H\n#endif\n")
            proc = subprocess.run([baseline.accept.tool("ss"), "verify", second, "--json"],
                                  capture_output=True, timeout=45)
            reject = json.loads(proc.stdout)
            require(proc.returncode and reject["code"] == "SS454" and not reject["ok"], "accepted extra source")
            result[name] = dict(pair=pair, code=reject["code"], checked=c.now())
            print(name, pair["classification"], pair["rows"], reject["code"], flush=True)
    return dict(sdk=identity(c.lineage.current()), pairs=result)


def check(data):
    original = alpha_delta.load()[0]
    require(data["sdk"] == identity(original["sdk"]) and data["pairs"].keys() == set(PAIRS), "D01 input set")
    for name, v in data["pairs"].items():
        r, e = original["runs"][name], original["extra"][name]
        p = v["pair"]
        require(p == dict(classification="roots_changed", mode=r["mode"], elf=r["elf"], config=r["config"],
                          inputs=r["source"]["inputs"], toolchain=r["source"]["toolchain"],
                          flags=e["route"]["canonical"], rows=e["route"]["rows"], hardware="N/A")
                and v["code"] == "SS454" and c.replay.utc(v["checked"]) >= c.replay.utc("2026-12-22T00:00:00Z"),
                "D01 relocation drift " + name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, help="target/alpha/rebuild verified projects")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    require(not args.save or args.reference, "fresh builds required")
    subprocess.run([sys.executable, c.ROOT / "tests/host/build_routes.py"], check=True, timeout=40)
    data = capture(args.reference) if args.reference else c.read(DATA)
    check(data)
    if args.save:
        c.write_new(DATA, data)
    print("PASS D01 relocation", "new builds" if args.reference else "receipt replay")
