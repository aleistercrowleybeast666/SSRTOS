"""Incremental firmware comparison for the PIO and CAN clock changes. No probe access."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re
import struct
import subprocess

import alpha_support as c
from alpha_support import require, identity
import alpha_delta as prior
import retest

OLD = "b1a06c5bb72997210a5348155dfdd8e9eabc3cd9"
REVISION = "e14a040d650bbaf9435f696085d7160b2e407240"
PREVIOUS = "9a34b01d1aae24578ad6a441b225825b1708b5ec48b442fa6eefa955d50a9ec8"
SAVED = c.RECORDS / "rebuild31.json"
PIN = "0834f13cd117ea9b2f09c6f052fb2c39a896f83883db766d02990c1f1814e217"
FLASH = 0x08000000
CODE = "f407ve-controller"


def load_image(base, key, builds):
    out = base / key / ".ss/build"
    expected, extra = builds["runs"][key], builds["extra"][key]
    return load_segments(out, expected, extra, c.prepare.BOARDS[key.split("-")[0]][0])


def load_segments(out, expected, extra, part):
    manifest = c.read(out / "evidence.json")
    hashes = {ext: c.digest(out / ("firmware." + ext)) for ext in ("bin", "hex", "elf", "map")}
    require(hashes["elf"] == expected["elf"] and hashes["bin"] == extra["bin"] and hashes["hex"] == extra["hex"]
            and all(manifest["files"]["firmware." + k] == v for k, v in hashes.items()), "artifact drift " + out.parents[1].name)
    blob = (out / "firmware.bin").read_bytes()
    segments = c.swd.flash_ranges((out / "firmware.elf").read_bytes(), part, 131072)
    require(len(blob) <= 131072 and all(blob[a-FLASH:a-FLASH+len(x)] == x for a, x in segments),
            "binary differs from LOAD bytes")
    raw_map = (out / "firmware.map").read_text("utf8")
    locations = {int(v, 16) - FLASH for v in re.findall(
        r"^ \.rodata[.][^\n]*?\s+(0x08[0-9a-fA-F]+)\s+0x10\s+libruntime\.a", raw_map, re.M)}
    return blob, locations, [(a-FLASH, len(x)) for a, x in segments]


def source_pair(key, before, after, prior_source=None):
    name = "platform/stm32/src/" + key[:4] + ".rs"
    old = (subprocess.check_output(["git", "show", OLD + ":" + name], cwd=c.ROOT)
           if prior_source is None else prior_source.read_bytes())
    new = (c.ROOT / name).read_bytes()
    require(sha256(old).hexdigest() == before["sdk"][name] and sha256(new).hexdigest() == after["sdk"][name],
            "wrong source transition")
    return ("/sdk\\" + name.replace("/", "\\")).encode(), old.splitlines(), new.splitlines()


def location_diff(first, second, sources):
    """Require all changed bits to belong to the line field of verified Rust .rodata descriptors."""
    a, left, seg_a = first
    b, right, seg_b = second
    path, old, new = sources
    require(len(a) == len(b) and seg_a == seg_b, "different program layout")
    changed = [j for j, (x, y) in enumerate(zip(a, b)) if x != y]
    locations = sorted({j - j%4 - 8 for j in changed})
    require(changed and set(locations) <= (left & right), "difference outside 16-byte .rodata")
    normal = bytearray(a)
    evidence = []
    for off in locations:
        require(any(at <= off and off+16 <= at+size for at, size in seg_a), "unloaded location")
        pointer, length, x, column = struct.unpack_from("<4I", a, off)
        p, count, y, col = struct.unpack_from("<4I", b, off)
        pos = pointer - FLASH
        require(pos >= 0 and (pointer, length, column) == (p, count, col) and length == len(path)
                and a[pos:pos+length] == b[pos:pos+length] == path
                and 1 <= x <= len(old) and 1 <= y <= len(new) and x != y
                and old[x-1] == new[y-1] and 1 <= column <= len(old[x-1])+1, "unsupported Rust location")
        evidence.append([off, x, y, column])
        struct.pack_into("<I", normal, off+8, y)
    require(normal == b, "unclassified byte")
    return dict(kind="source-location", changed_bytes=len(changed), locations=evidence)


def builds(data, ref, sdk):
    require(data["schema"] == "ssrtos-compare-2" and data["previous"] == PREVIOUS == identity(ref)
            and data["sdk"] == identity(sdk) == c.lineage.CAN_PLL
            and ref["runs"].keys() == data["cases"].keys() and len(data["cases"]) == 142,
            "wrong baseline, SDK or build set")
    rows, extra = {}, {}
    for key, record in data["cases"].items():
        rows[key], extra[key] = prior.expand(ref, key, record, sdk)
    return dict(ref, runs=rows, extra=extra, revision=REVISION, sdk=sdk)


def collect(old, new):
    ref, sdk = prior.load()[0], c.lineage.current()
    changes = {k: prior.entry(ref, k, new / k, sdk) for k in sorted(ref["runs"])}
    result = dict(schema="ssrtos-compare-2", previous=identity(ref), sdk=identity(sdk),
                  cases=changes, difference={})
    after = builds(result, ref, sdk)
    for key in sorted(changes):
        a = load_image(old, key, ref)
        b = load_image(new, key, after)
        if "elf" not in changes[key]:
            require(a == b, "different payload despite identical binaries")
            continue
        require(a[0] != b[0], "missing binary difference")
        if key == CODE:
            first, second = a[0], b[0]
            result["difference"][key] = dict(kind="code-layout", changed_bytes=sum(
                x != y for x, y in zip(first, second)) + abs(len(first)-len(second)))
        else:
            result["difference"][key] = location_diff(a, b, source_pair(key, ref, after))
        retest.context(key, ref, sdk, new / key)
    return result


def validate(data):
    ref, sdk = prior.load()[0], c.lineage.current()
    current = builds(data, ref, sdk)
    delta = {k for k, entry in data["cases"].items() if "elf" in entry}
    require(delta == set(data["difference"]) and CODE in delta, "missing changed images")
    for key in delta:
        d = data["difference"][key]
        require(key.startswith(("f407ve-", "h743zi-")) and current["runs"][key]["mode"] == "Protected"
                and type(d["changed_bytes"]) is int and d["changed_bytes"] > 0, "unknown comparison")
        growth = current["runs"][key]["image"]["flash"] - ref["runs"][key]["image"]["flash"]
        if key == CODE:
            require(d["kind"] == "code-layout" and growth == 160, "CAN review required")
        else:
            require(d["kind"] == "source-location" and growth == 0 and
                    len(d["locations"]) <= d["changed_bytes"] <= 4*len(d["locations"]), "not metadata only")
            offsets = [e[0] for e in d["locations"]]
            require(offsets == sorted(set(offsets)) and all(
                0 <= addr < 131072 and not addr % 4 and 0 < x < y and col >= 1
                for addr, x, y, col in d["locations"]), "invalid metadata comparison")
    return current, delta


def load():
    require(c.digest(SAVED) == PIN, "unreviewed incremental comparison")
    return validate(c.read(SAVED))


SCAN = "bad12556ecbcb4b81507393e2d5d73fe7543421249c10a8527dfee05aa918462"


def objects_for(current, changed):
    # Compact lossless delta of the full, new offline scan. No hardware
    # pairing here. That requires a subsequent board record per changed ELF.
    import objects
    report = c.read(objects.ARCHIVE)
    require(c.digest(objects.ARCHIVE) == "e43d41b89419bee4b98ed887e7cdfa3c912cd3dbdee5e8882d10648c9009b886",
            "earlier object archive changed")
    report.update(firmware=identity(current), revision=current["revision"])
    for key in changed:
        report["runs"][key]["elf"] = current["runs"][key]["elf"]
    sites = report["runs"][CODE]["sites"]
    sites["mask"]["fatal"] += 56
    sites["registers"]["CONTROL"] += 56
    require(identity(report) == SCAN and report["inputs"] == objects.elf.fingerprints(objects.elf.SOURCES)
            and set(report["runs"]) == {k for k, r in current["runs"].items() if r["mode"] == "Protected"}
            and all(r["elf"] == current["runs"][k]["elf"] for k, r in report["runs"].items()),
            "different object inventory")
    return report


def negative():
    """Exercise the location discriminator independently of the archive pin."""
    from link_check import reject
    name = b"/sdk/file.rs"
    seg = [(0, 64)]
    def word(line, column=2):
        return struct.pack("<4I", FLASH+16, len(name), line, column) + name + bytes(48-len(name))
    first, second = (word(1), {0}, seg), (word(2), {0}, seg)
    src = name, [b"same"], [b"new", b"same"]
    require(location_diff(first, second, src)["locations"] == [[0, 1, 2, 2]], "bad positive control")
    count = 0
    for row in (first, (word(2), set(), seg), (word(2), {0}, [(0, 8)]),
                (word(2, 1), {0}, seg), (word(3), {0}, seg), (word(2) + b"X", {0}, seg),
                (word(2)[:-1]+b"X", {0}, seg), (word(2).replace(b"file", b"xxxx"), {0}, seg)):
        count += reject(location_diff, first, row, src)
    for field in ((name, [b"else"], src[2]), (name, src[1], [b"new", b"other"]), (name[:-1], *src[1:])):
        count += reject(location_diff, first, second, field)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("PRIOR", "CURRENT"))
    args = parser.parse_args()
    new, modified = load()
    data = c.read(SAVED)
    report = objects_for(new, modified)
    if args.compare:
        import objects
        require(objects.scan(args.compare[1].resolve(), new) == report, "different ARM scan")
        require(collect(*(f.resolve() for f in args.compare)) == data, "incremental comparison differs")
    print("PASS", len(new["runs"]), "builds,", len(new["runs"])-len(modified), "identical",
          dict(Counter(item["kind"] for item in data["difference"].values())), "ARM objects", len(report["runs"]),
          "negative controls", negative(), "not a hardware verdict")
