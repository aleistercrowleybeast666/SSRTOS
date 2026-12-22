"""Exact comparison of Alpha builds to the previous device campaign."""
import argparse
from collections import Counter
from pathlib import Path
import alpha_support as c
from alpha_support import require, identity, board_delta as bd, lineage
import refresh
PIN = "9c45fd83adc2c7fa3edbe8ef01b95df607524004"
REFERENCE = "529da5547ed051a2ec664b59f368bec063c9d46b0a5fc3c5f0650003f766e875"
ARCHIVE = "ae5340e6c9b2c9808d8b7cf7db538f63a74546e637e6692b97815629c5cc8b11"

DATA = c.RECORDS / "rebuild.json"


def entry(ref, key, project, sdk):
    before = ref["runs"][key]
    row, extra, tools, real = bd.inspect(project)
    stamp = c.read(project / ".ss/alpha-build.json")
    require(stamp["elf"] == row["elf"] and real == sdk and
            tools == ref["tools"][before["source"]["toolchain"]], "different SDK, toolchain or verification")
    out = dict(commands=row["source"]["commands"], checked=stamp["checked"], pair=identity([row, extra]))
    if row["elf"] != before["elf"]:
        out.update(elf=row["elf"], kernel=row["source"]["kernel"], bin=extra["bin"], hex=extra["hex"],
                   flash=row["image"]["flash"])
    require(expand(ref, key, out, sdk) == (row, extra),
            "additional changes to app, compiler, RAM, mode, clocks or configuration " + key)
    return out


def expand(ref, key, item, sdk):
    old, e = ref["runs"][key], ref["extra"][key]
    base = {"commands", "pair", "checked"}
    new = {"elf", "kernel", "bin", "hex", "flash"}
    require(set(item) in (base, base | new) and item["checked"] and
            c.replay.utc(item["checked"]) >= c.replay.utc("2026-12-22T00:00:00Z"), "bad comparison")
    row = dict(old, source=dict(old["source"], commands=item["commands"],
                                inputs=identity(dict(project=old["project"], sdk=sdk))))
    extra = dict(e)
    if "elf" in item:
        require(item["elf"] != old["elf"]
                and item["bin"] != e["bin"] and item["hex"] != e["hex"]
                and type(item["flash"]) == int and 0 < item["flash"] <= 131072, "mislabelled change")
        row.update(elf=item["elf"], image=dict(row["image"], flash=item["flash"]))
        row["source"]["kernel"] = item["kernel"]
        extra.update(hex=item["hex"], bin=item["bin"])
    extra.update(route=dict(e["route"], row=identity(row), raw=item["commands"]))
    bd.verify_extra(row, extra)
    require(identity([row, extra]) == item["pair"], "altered comparison " + key)
    return row, extra


def collect(path):
    ref, sdk = refresh.reference(), lineage.current()
    cases = {k: entry(ref, k, path / k, sdk) for k in sorted(ref["runs"])}
    return dict(schema="ssrtos-alpha-compare-1", sdk=identity(sdk), previous=identity(ref), cases=cases)


def validate(data, *, fresh=False):
    ref = refresh.reference()
    sdk = lineage.current() if fresh else lineage.campaign()
    require(data["schema"] == "ssrtos-alpha-compare-1" and data["previous"] == identity(ref) == REFERENCE
            and data["sdk"] == identity(sdk) and ref["runs"].keys() == data["cases"].keys(),
            "missing evidence or configuration")
    rows, extra, changes = {}, {}, set()
    for key, item in data["cases"].items():
        rows[key], extra[key] = expand(ref, key, item, sdk)
        if "elf" in item:
            changes.add(key)
    return dict(ref, runs=rows, extra=extra, revision=PIN, sdk=sdk), changes


def load():
    require(c.digest(DATA) == ARCHIVE, "different 142-image archive")
    return validate(c.read(DATA))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collect', type=Path, help="fresh rebuild folder, never touches hardware")
    args = parser.parse_args()
    data = collect(args.collect.resolve()) if args.collect else c.read(DATA)
    result, changes = validate(data, fresh=bool(args.collect))
    if args.collect:
        c.write_new(DATA, data)
    print("Total", len(result["runs"]), "matched", len(result["runs"]) - len(changes))
    print("Changes", Counter(k.split("-",1)[1] for k in changes))
