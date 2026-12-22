"""Current configuration and named-symbol projection. P0 records remain in validation/."""
import argparse
import csv
from functools import lru_cache
import io
import re
import subprocess

import alpha_support as c
import delta31
import media32
from alpha_support import require, identity
import config_complexity as p0
from config_complexity import enabled, name
import source_inventory as inventory

SAVED = c.RECORDS / "screen.json"
EXTRA = {
    "media.storage_call": "runtime::driver::media::<impl runtime::Runtime>::storage_call",
    "media.call": "ss_driver::media::Service<H,_>::call",
    "nor.next_write": "ss_stm32::nor::Port<R>::next_write",
    "ss_media.Media_Locate": "Media_Locate",
}


@lru_cache
def inputs():
    tables, summary = inventory.scan()
    require(tables[inventory.SUMMARY] == (c.RECORDS / "review.json").read_bytes(), "unreviewed source")
    rows = [r for r in csv.DictReader(io.StringIO(tables["functions.csv"].decode()))
            if r["layer"] in {"arch/arm", "driver", "platform/stm32", "sdk"} and int(r["estimate"]) > 15]
    require(len(set(map(symbol, rows))) == len(set(map(name, rows))) == len(rows) == 31, "inspect candidates")
    base, _ = delta31.load()
    extra = {k: v["row"] for k, v in media32.load()["builds"].items()}
    runs = {**base["runs"], **extra}
    require(len(runs) == 147, "image population")
    return rows, runs, identity([summary, runs, p0.tool_versions(), c.digest(c.HERE / "screen.py"),
                                 c.digest(c.ROOT / "tests/acceptance/config_complexity.py")])


def symbol(row):
    return EXTRA[name(row)] if name(row) in EXTRA else p0.symbol(row)


def eligible(row, cfg):
    if name(row) == "nor.next_write":
        return 'feature="nor-write"' in cfg["stm32"]
    if name(row) in EXTRA:
        return "ss_media" in cfg["runtime"]
    return p0.eligible(row, cfg)


def projected(row, cfg):
    if name(row) == "ss_media.Media_Locate":
        # Conservative source union: retain the optional QSPI guard on SD too.
        return int(row["estimate"])
    return p0.projected(row, cfg)


def symbols(paths, wanted):
    """One symbol can exist in several monomorphizations or linked applications."""
    answer = {path: {} for path in paths}
    for start in range(0, len(paths), 10):
        subset = paths[start:start+10]
        result = subprocess.run(["arm-none-eabi-nm", "-C", "-A", "-S", "--defined-only", *subset],
                                capture_output=True, timeout=90, check=True)
        require(not result.stderr.strip(), "nm diagnostic")
        seen = set()
        for line in result.stdout.decode("utf8", "replace").splitlines():
            m = re.fullmatch(r"(.+?):([0-9a-f]+) ([0-9a-f]+) [tT] (.*)", line)
            if not m:
                continue
            path = c.Path(m[1])
            require(path in subset, "unexpected object")
            seen.add(path)
            if m[4] in wanted:
                answer[path].setdefault(wanted[m[4]], []).append([int(m[2], 16), int(m[3], 16)])
        require(seen == set(subset), "missing text")
    return answer


def collect(root, media_root=None):
    rows, runs, source = inputs()
    targets, records = {}, {}
    for key, run in runs.items():
        folder_root = root if "-" in key else media_root
        require(folder_root is not None, "supply both verified image directories")
        d = folder_root / key
        folder = d / ".ss/build"
        elf, cmd = folder / "firmware.elf", folder / "commands.json"
        cpu = "h743" if key == "pair_build_only" else key[:4]
        require(c.digest(elf) == run["elf"] and c.digest(cmd) == run["source"]["commands"], "wrong ELF " + key)
        commands = c.read(cmd)
        flags = p0.configuration(commands, cpu, run["mode"])
        targets[key] = [elf]
        apps = {}
        for row in commands:
            if row[0] != "arm-none-eabi-gcc" or "-c" not in row or not row[row.index("-c")+1].endswith(
                    ("ss_shell.c", "ss_media.c")):
                continue
            index = re.fullmatch(r"user_(\d+)_(?:shell|media)\.o", row[-1])
            require(index, "unexpected application file")
            i = int(index[1])
            app = folder / f"app_{i}" / "app.elf"
            entry = c.read(folder / "image.json")["applications"][i]
            blob = app.with_suffix(".bin")
            require(entry["elf_sha256"] == c.digest(app) and entry["bin_sha256"] == c.digest(blob)
                    and blob.stat().st_size > 0 and blob.read_bytes() in elf.read_bytes(), "application mismatch")
            if app not in targets[key]:
                targets[key].append(app)
                apps[str(i)] = entry["elf_sha256"]
        scores = {name(r): projected(r, flags) for r in rows if eligible(r, flags)}
        records[key] = dict(flags=flags, scores=scores, symbols={}, apps=apps)
    found = symbols([p for files in targets.values() for p in files], {symbol(row): name(row) for row in rows})
    for key, paths in targets.items():
        for path in paths:
            for fn, hits in found[path].items():
                records[key]["symbols"].setdefault(fn, []).extend(hits)
    return dict(schema="ssrtos-alpha-screen-v1", source=source, rows=records)


def review(data):
    rows, runs, source = inputs()
    require(data["schema"] == "ssrtos-alpha-screen-v1" and data["source"] == source
            and data["rows"].keys() == runs.keys(), "wrong source or firmware set")
    for key, rec in data["rows"].items():
        flags = rec["flags"]
        rt = set(flags["runtime"])
        cpu = "h743" if key == "pair_build_only" else key[:4]
        require(all(flags[k] == sorted(set(flags[k])) for k in ("runtime", "stm32"))
                and rt.intersection({"ss_f103", "ss_f407", "ss_g474", "ss_h743"}) == {"ss_" + cpu}
                and ("ss_cycle_budget" in rt) == (runs[key]["mode"] == "Protected")
                and ("ss_media" in rt) == ("-" not in key)
                and (flags["shell"] is not None) == ("ss_shell" in rt)
                and bool(rec["apps"]) == bool(rt & {"ss_media", "ss_shell"})
                and all(c.replay.digest(d) for d in rec["apps"].values()), "wrong configuration " + key)
        candidates = {name(r): projected(r, flags) for r in rows if eligible(r, flags)}
        require(candidates == rec["scores"] and all(type(n) is int for n in rec["scores"].values())
                and rec["symbols"].keys() <= candidates.keys(), "wrong projection " + key)
        for hits in rec["symbols"].values():
            require(hits and len(set(map(tuple, hits))) == len(hits), "duplicate location")
            for address, size in hits:
                require(type(address) is int and type(size) is int and address % 2 == 0
                        and 0x08000000 <= address < address + size <= 0x08020000, "wrong location")
    pair = data["rows"]["pair_build_only"]["symbols"]
    require(all(fn in pair for fn in EXTRA) and len(pair["media.call"]) == len(pair["ss_media.Media_Locate"]) == 2,
            "dual media symbol set")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=c.Path)
    parser.add_argument("--media-images", type=c.Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    require(bool(args.images) == bool(args.media_images) and (not args.save or args.images),
            "collect from both verified image directories to save")
    data = collect(args.images.resolve(), args.media_images.resolve()) if args.images else c.read(SAVED)
    review(data)
    if args.save:
        c.write_new(SAVED, data)
    else:
        require(data == c.read(SAVED), "ELF symbol drift")
    cases = data["rows"].values()
    print("PASS", len(cases), "profiles,", sum(len(r["scores"]) for r in cases), "candidate pairs,",
          sum(len(r["symbols"]) for r in cases), "matched pairs,",
          sum(len(h) for r in cases for h in r["symbols"].values()), "symbol occurrences")


if __name__ == "__main__":
    main()
