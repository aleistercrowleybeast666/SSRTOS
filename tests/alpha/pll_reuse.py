"""Bind the SSC1 PLL campaign to the Alpha SDK by rebuilding, without resetting a board."""
import argparse
from pathlib import Path
import alpha_support as c
from alpha_support import require
import baseline
import pll

DATA = c.RECORDS / "pll-reuse.json"


def collect(root):
    rows = {}
    for k in pll.CASES:
        p = (root / k).resolve()
        if not p.exists():
            pll.make(p, k)
            baseline.command(p, "build")
        row, extra, tools, sdk = c.board_delta.inspect(p, verify=True)
        require(sdk == c.lineage.current() and tools == c.read(c.board_delta.BUILDS)["tools"][row["source"]["toolchain"]],
                "unrecognized build")
        rows[k] = dict(row=row, extra=extra, verified=c.now())
        print("verified", k, row["elf"], flush=True)
    return rows


def check(rows):
    source = c.read(pll.RESULT)
    sdk = c.lineage.current()
    require(source.keys() == rows.keys() == set(pll.CASES), "incomplete transfer")
    for name, data in rows.items():
        old, r, extra = source[name], data["row"], data["extra"]
        pll.check(name, old)
        c.board_delta.verify_extra(r, extra)
        src = r["source"]
        require(r["mode"] == "Standard" and src["inputs"] == c.identity(dict(project=r["project"], sdk=sdk))
                and r["project"] == old["source"]["project"] and r["image"] == old["image"]
                and all(src[k] == old["source"][k] for k in ("toolchain", "kernel"))
                and extra["route"] == dict(old["source"]["normalized"], raw=src["commands"], row=c.identity(r))
                and r["elf"] == old["program"]["elf"] and all(extra[k] == old[k] for k in ("bin", "hex", "rates"))
                and c.replay.utc(data["verified"]) > c.replay.utc(old["observation"]["observed_utc"]),
                "cannot reuse timing observations for " + name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, help="directory for four projects")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    require(not args.save or args.build, "need new artifacts")
    if args.build:
        args.build.mkdir(exist_ok=True, parents=True)
    result = collect(args.build) if args.build else c.read(DATA)
    check(result)
    if args.save:
        c.write_new(DATA, result)
    print("PASS 4 SSC1 profiles, same command flags, ELF/HEX/BIN, target, tools and clocks")
