"""Start fresh intervals on previously verified test sites without another erase or reset.

This path is deliberately separate from programming. Each selected station must have
an earlier successful program event, the pinned source set, a matching physical unit
and a full read-back before starting a new monotonic clock. No time is imported.
"""
from argparse import ArgumentParser
import json
from pathlib import Path

import alpha_support as c
from alpha_support import require
import night
import port_inputs as ports


def receipt(item, label):
    require(item.get("phase") in ("program", "installed") and item.get("board") == label,
            "no matching programming event")
    raw = item["sample"]
    require(raw["instance"] == label and raw["verified"] is True and raw["artifact"] == "PASS"
            and raw["mode"] == "Protected" and c.replay.digest(raw["elf"]), "incomplete prior verification")
    return raw


def read_first(folder, label):
    source = (folder / label / "events.jsonl").resolve(strict=True)
    require(source.parent.parent == folder and source.parent.name == label, "redirected station")
    with source.open(encoding="utf8") as stream:
        return receipt(json.loads(next(stream)), label)


def main():
    p = ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--parent", type=Path, required=True)
    p.add_argument("--targets", type=Path, required=True)
    p.add_argument("--select", nargs="+", required=True)
    p.add_argument("--previous", type=Path, required=True)
    p.add_argument("--seconds", type=int, required=True)
    p.add_argument("--period", type=int, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--observe", action="store_true")
    args = p.parse_args()
    sites = night.select_instances(c.read(args.targets), args.select)
    folder = args.previous.resolve(strict=True)
    previous = {k: read_first(folder, k) for k in sites}
    ports.check_host()
    ports.inputs()
    for k, row in previous.items():
        require(sites[k]["profile"] in ("f407ve", "h743zi") and
                c.prepare.BOARDS[sites[k]["profile"]][0] == row["model"], "receipt target mismatch")
        print("Selected", k, row["model"], row["elf"][:16])
    if args.observe:
        night.run(args.parent.resolve(strict=True), sites, args.output.resolve(), args.seconds, args.period,
                  False, ports=True, prior_sites=previous)
    else:
        print("Plan only. No probe access.")


if __name__ == "__main__":
    main()
