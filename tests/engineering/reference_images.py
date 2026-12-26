"""Replay complete flash payloads for the preview's representative groups.

Use the exact same private layout directory as port_recheck.py. The additional
archives are issued by protected_orders.py. No probe, code modification or
test firmware is involved. Only a digest at a checked, non-executable data
section is masked, in host memory and solely to make a comparison.
"""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tomllib
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import stm32_modes as modes
import stm32_reference as ref
from stm32_reference import require


def address(elf, count):
    """Locate the sole SS configuration section and the vector table."""
    require(elf[:6] == b"\x7fELF\x01\x01" and len(elf) >= 52 and
            struct.unpack_from("<H", elf, 18)[0] == 40, "not little-endian ARM ELF32")
    start = struct.unpack_from("<I", elf, 32)[0]
    width, n, names = struct.unpack_from("<HHH", elf, 46)
    require(width == 40 and 0 < names < n <= 256 and start+n*width <= len(elf), "section table")
    sections = [struct.unpack_from("<10I", elf, start+i*width) for i in range(n)]
    pos, length = sections[names][4:6]
    require(pos+length <= len(elf), "truncated names")
    strings = elf[pos:pos+length]
    checked = {}
    for name, kind, flags, vma, offset, size, *_ in sections:
        require(name < length and b"\0" in strings[name:], "section name")
        label = strings[name:strings.index(b"\0", name)]
        if label not in (b".ss_config", b".vectors"):
            continue
        require(label not in checked and kind == 1 and flags & 7 == 2 and
                offset+size <= len(elf), "ambiguous or executable identity field")
        checked[label] = (vma, size, elf[offset:offset+size])
    require(set(checked) == {b".ss_config", b".vectors"}, "missing configuration or vectors")
    base, end, _ = checked[b".vectors"]
    vma, size, header = checked[b".ss_config"]
    require(base == 0x08000000 and end == 4*(16+count) and
            vma >= base+end and vma % 4 == 0 and size == 44 and vma+size <= base+131072,
            "unexpected vector or identity position")
    return vma - base, header


def fingerprint(elf, binary, image, row):
    """Check the image, then compare every byte except the project digest."""
    im = deepcopy(image)
    require(sha256(elf).hexdigest() == im["elf_sha256"] and sha256(binary).hexdigest() == im["bin_sha256"]
            and im["outcome"] == "IMAGE_CONSISTENT" and im["mode"] == "Protected"
            and im["simulation"] is False and im["cpu"] == row["cpu"] and im["fpu"] == row["fpu"]
            and im["flash"]["base"] == 0x08000000 and im["flash"]["capacity"] == 131072
            and 0 < len(binary) <= 131072 and im["interrupts"] == row["irq_count"],
            "artifact or vector mismatch")
    require(im["ram"]["capacity"] == row["ram_bytes"] and im["ram_bank"] == "Main"
            and im["clock_tree"]["source"] == "HSI" and im["clock_tree"]["cpu_hz"] == row["clock_hz"]
            and not im["cache"]["compiled"] and not im["cache"]["instruction_requested"]
            and not im["cache"]["data_requested"], "different memory, clock or cache")
    timer = im["time_enforcement"]
    require(timer["source"] == "TIM5_CH1" and timer["irq"] == 50
            and timer["forced_compare_vector"] is True and timer["hardware_status"] == "UNKNOWN"
            and timer["proven_stop_bound"] is None and timer.get("reset_port_binding") is None,
            "different time enforcement")
    # The older inspector wrote 'null' for this unused reset-only field.
    timer.pop("reset_port_binding", None)
    start, header = address(elf, row["irq_count"])
    tag = im["configuration_sha256"]
    require(ref.digest(tag) and header == b"SSCFG01\0\0\1\1\1"+bytes.fromhex(tag)
            and binary[start:start+44] == header and binary.count(header) == 1, "configuration stamp")
    for k in ("configuration_sha256", "bin_sha256", "hex_sha256", "elf_sha256"):
        require(ref.digest(im.pop(k)), "missing input hash")
    offset = start+12
    masked = binary[:offset]+bytes(32)+binary[offset+32:]
    return dict(configuration=tag, report=ref.identity(im), program=sha256(masked).hexdigest(), offset=offset)


def same_payload(current, base, offset):
    require(0 <= offset <= len(base)-32 and len(current) == len(base)
            and current[:offset] == base[:offset] and current[offset+32:] == base[offset+32:],
            "difference outside the verified configuration stamp")
    return sum(a != b for a, b in zip(current[offset:offset+32], base[offset:offset+32], strict=True))


FILES = ["hardware.toml", "system.toml", ".ss/build/image.json",
         ".ss/build/firmware.elf", ".ss/build/firmware.bin", ".ss/build/firmware.hex"]


def read_files(name, member, layouts, cache):
    if member:
        with ZipFile(cache / (name+".zip")) as archive:
            require(all(archive.namelist().count(k) == 1 and
                        archive.getinfo(k).file_size <= 16*1024*1024 for k in FILES), "bad archive")
            return [archive.read(k) for k in FILES]
    return [(layouts / name / k).read_bytes() for k in FILES]


def starter(name, inputs, row, ledger, inspected):
    hw, system, report, elf, binary, hexfile = inputs
    meta = json.loads(report)
    a, b = tomllib.loads(hw.decode()), tomllib.loads(system.decode())
    require(a["mcu"] == name == ledger["built"] and a["package"] == row["package"] and
            a["board"] == "SWD-HSI" and not a.get("pins") and not a.get("devices")
            and not a.get("bindings") and not a.get("vendor") and b["mode"] == "Protected"
            and b["kernel"]["mpu"] and b["kernel"]["recovery"] and b["kernel"]["enforce_permissions"]
            and b["build"]["opt"] == "0" and not b["build"]["lto"] and b["build"]["lean"]
            and b["build"]["impact"], name+" non-stock inputs")
    require(meta["hex_sha256"] == sha256(hexfile).hexdigest() and
            meta["ram"]["all_banks_bytes"] == ledger["ram"] and
            meta["flash"]["programmed_bytes"] == ledger["flash"], name+" size or HEX")
    if inspected:
        require(ref.identity(meta) == inspected["before"], name+" baseline report")
        updated = deepcopy(meta)
        require(updated["time_enforcement"].pop("reset_port_binding", None) is None and
                ref.identity(updated) == inspected["after"], name+" revised report")
    result = dict(part=name, checks=ledger["model_checks"])
    for key, blob in zip(("hardware", "system", "elf", "binary"), (hw, system, elf, binary), strict=True):
        result[key] = sha256(blob).hexdigest()
        require(result[key] == ledger[key], name+" "+key+" identity changed")
    return dict(result, **fingerprint(elf, binary, meta, row)), binary


def evidence(index, table, builds, more, mapping, layouts, cache):
    groups = ref.plan(index, table)
    baseline = {r["built"]: r for r in builds["results"]}
    updates = json.loads((ref.LAB/"port-recheck.json").read_bytes())["results"]
    linked = modes.linked_orders(more, builds, index, mapping)
    receipts = {**baseline, **linked}
    selected = {p for p, r in groups.items() if r["kind"] == "common"}
    anchors = {r[0] for r in ref.FAMILIES.values()}
    current, payloads = {}, {}
    for part in sorted(selected.intersection(receipts), key=lambda k: (k not in anchors, k)):
        raw = read_files(part, part in linked, layouts, cache)
        row, body = starter(part, raw, index[part], receipts[part], updates.get(part))
        anchor = groups[part]["reference"]
        if part == anchor:
            payloads[part] = body
        row.update(reference=anchor, different_bytes=same_payload(body, payloads[anchor], row["offset"]))
        current[part] = row
    missing = sorted(selected-current.keys())
    record = dict(schema=1, physical="NOT RUN", status="UNKNOWN" if missing else "PASS",
                  inputs=ref.pinned(), images=current, missing=missing)
    ref.verify_images(record, groups, receipts)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--layouts", required=True, type=Path)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--orders", type=Path, default=ref.LAB/"protected-orders.json")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    require(ref.sha(args.cli) == ref.pinned()["cli"], "use the recorded reference CLI")
    stock = json.loads(subprocess.check_output([args.cli.resolve(), "stm32", "modes", "--json"]))["data"]
    table = json.loads((ROOT/"docs/stm32-support.json").read_bytes())
    index = modes.catalogue(stock, table, json.loads((ROOT/modes.HISTORY).read_bytes())["runs"])
    build = modes.load_record("protected-layouts", "protected_ports")
    record = evidence(index, table, build, json.loads(args.orders.read_bytes()),
                      modes.representatives(build, index), args.layouts, args.cache)
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(record, sort_keys=True, indent=2)+"\n")
    print(record["status"], len(record["images"]), "individual comparisons,",
          len(record["missing"]), "missing. Only configuration digest excluded. No board access.")
    return 1 if record["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
