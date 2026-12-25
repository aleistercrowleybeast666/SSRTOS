"""Deterministic local output. The developer selects a retained generation, never edits a template in place."""
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from inventory import IDENT, checked_file, digest, encode, require

PRELUDE = """// @generated. Local analysis and typed access for reviewed registers only.
#![no_std]
pub trait Io {
    fn read32(&mut self, address: u32) -> u32;
    fn write32(&mut self, address: u32, value: u32);
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub enum AccessError { ReservedBits }
"""
READ = {"read": "read", "clear-on-read": "take_and_clear", "pop": "pop"}
WRITE = {"w1c": "clear_flags", "write": "write", "push": "push", "atomic": "atomic_write"}


def registers(data):
    lines = [PRELUDE]
    for name, dev in sorted(data["devices"].items()):
        require(IDENT.fullmatch(name), "invalid peripheral name")
        if dev["base"] is None:
            continue
        base = dev["base"]
        require(type(base) is int and 0 <= base < 2**32, "invalid address")
        lines.append(f"pub mod ip_{name.lower()} {{")
        lines.append(f"    pub const BASE: u32 = {base:#010x};")
        for key, reg in sorted(dev["registers"].items()):
            require(IDENT.fullmatch(key), "invalid register name")
            address = base + reg["offset"]
            require(address < 2**32, "invalid register range")
            lines.append(f"    pub mod reg_{key.lower()} {{")
            lines.append(f"        pub const ADDRESS: u32 = {address:#010x};")
            for fld, desc in sorted(reg["fields"].items()):
                require(IDENT.fullmatch(fld), "invalid field name")
                lines.append(f'        pub const MASK_{fld.upper()}: u32 = {desc["mask"]:#010x};')
            if reg.get("reset") is not None:
                lines.append(f'        pub const RESET: u32 = {reg["reset"]:#010x};')
            if "reviewed" in reg:
                require(address % 4 == 0, "unaligned access")
                op = reg["reviewed"]["operation"]
                if op in READ:
                    lines.append(f"        pub fn {READ[op]}(io:&mut impl crate::Io)->u32 {{ io.read32(ADDRESS) }}")
                else:
                    mask = reg["reviewed"]["mask"]
                    lines += [f"        pub fn {WRITE[op]}(io:&mut impl crate::Io, value:u32)->Result<(),crate::AccessError> {{",
                              f"            if value & !{mask:#010x}u32 != 0 {{ return Err(crate::AccessError::ReservedBits); }}",
                              "            io.write32(ADDRESS, value);", "            Ok(())", "        }"]
            lines.append("    }")
        lines.append("}")
    return ("\n".join(lines) + "\n").encode()


def bindings(data):
    names, irqs, dma = [], {}, {}
    for key, dev in sorted(data["devices"].items()):
        if dev["base"] is None:
            continue
        require(key.upper() not in names and IDENT.fullmatch(key), "invalid or duplicate controller")
        names.append(key.upper())
        for vector in sorted(set(dev["irq"].values()) | ({dev["route"]["irq"]} if dev["route"] else set())):
            require(0 <= vector < 496, "invalid vector")
            irqs.setdefault(vector, []).append(len(names)-1)
        for info in dev["dma"]:
            if info["request_id"] is not None:
                require(IDENT.fullmatch(info["signal"]) and 0 <= info["request_id"] <= 255, "invalid DMA request")
                dma[info["signal"]] = info["request_id"]
    h = ["/* @generated. Inventory identifiers, not application grants. */",
         "#ifndef __SS_CHIP_H", "#define __SS_CHIP_H"]
    rs = ["// @generated. Handler indices do not imply an enabled vector.", "#![no_std]"]
    for i, name in enumerate(names):
        h.append(f"#define SS_CHIP_{name} {i}u")
        rs.append(f"pub const {name}: usize = {i};")
    for name, num in sorted(dma.items()):
        h.append(f"#define SS_DMAMUX_{name} {num}u")
        rs.append(f"pub const DMAMUX_{name}: u8 = {num};")
    h += ["#endif", ""]
    rs += ["pub fn irq_owners(irq: u16) -> &'static [usize] {", "    match irq {"]
    rs += [f"        {n} => &{owners}," for n, owners in sorted(irqs.items())]
    rs += ["        _ => &[],", "    }", "}", ""]
    return {"ss_chip.h": "\n".join(h).encode(), "bindings.rs": "\n".join(rs).encode(),
            "dispatch.json": encode(dict(devices=names, vectors=irqs, requests=dma))}


def create(data):
    data["status"]["generated"] = True
    report = {k: data[k] for k in ("part", "identity", "startup", "memory", "pads", "clock_tree", "status", "warnings")}
    report["devices"] = {name: {k: d.get(k) for k in ("group", "version", "pins", "base", "irq", "dma", "route")}
                         for name, d in data["devices"].items()}
    files = {"model.json": encode(data), "studio.json": encode(report), "registers.rs": registers(data), **bindings(data)}
    start = data["startup"]
    if start:
        ram, = [bank for bank in data["memory"] if bank["link"]]
        files["memory.ld"] = ("/* Linker input for the selected bank, no secondary regions implied. */\nMEMORY\n{\n"
                               f'  FLASH (rx) : ORIGIN = {start["flash_base"]:#010x}, LENGTH = {start["flash_bytes"]}\n'
                               f'  RAM (rwx) : ORIGIN = {ram["address"]:#010x}, LENGTH = {ram["size"]}\n}}\n').encode()
        files["startup.rs"] = ("// HSI reset contract for the reviewed startup adapter.\n#![no_std]\n"
                                f'pub const RESET_HZ: u32 = {start["hsi"]};\n'
                                f'pub const IRQ_COUNT: usize = {start["vectors"]};\n'
                                f'pub const CACHE_LINE: usize = {start["cache_line"]};\n'
                                f'pub const MAIN_RAM: (u32, u32) = ({ram["address"]:#010x}, {ram["size"]});\n').encode()
    source = dict(schema=1, part=data["part"], inputs=data["inputs"], files={k: digest(v) for k, v in files.items()},
                  license="SSRTOS templates MIT, local inputs retain their terms. No redistribution inferred.")
    files["manifest.json"] = encode(source)
    return files


def verify(folder, key):
    require(re.fullmatch("[0-9a-f]{64}", key), "invalid generation ID")
    path = folder / "versions" / key
    require(path.resolve() == path and path.is_dir(), "invalid generation directory")
    manifest = checked_file(path / "manifest.json")
    require(digest(manifest) == key, "modified generation manifest")
    row = json.loads(manifest)
    require({p.name for p in path.iterdir()} == set(row["files"]) | {"manifest.json"}, "edited file set")
    for name, expected in row["files"].items():
        require(re.fullmatch(r"[a-z_]+\.[a-z]+", name) and digest(checked_file(path / name)) == expected,
                "modified generated file, move edits to a manual layer")
    return row


def publish(folder, files=None, revision=None):
    folder = folder.resolve()
    versions = folder / "versions"
    pointer = folder / "current.json"
    if files is not None:
        versions.mkdir(exist_ok=True, parents=True)
    require(versions.resolve() == versions and versions.is_dir() and not pointer.is_symlink(), "bad output path")
    old, previous = None, {}
    if pointer.exists():
        old = json.loads(checked_file(pointer))
        require(set(old) == {"schema", "generation"} and old["schema"] == "ssrtos-chip-1", "foreign pointer")
        previous = verify(folder, old["generation"])["files"]
    if files is not None:
        revision = digest(files["manifest.json"])
        destination = versions / revision
        if not destination.exists():
            tmp = Path(tempfile.mkdtemp(dir=versions, prefix="stage-"))
            try:
                for name, content in files.items():
                    (tmp / name).write_bytes(content)
                tmp.rename(destination)
            finally:
                if tmp.exists():
                    shutil.rmtree(tmp)
    row = verify(folder, revision)
    changed = sorted(k for k in previous.keys() | row["files"].keys() if previous.get(k) != row["files"].get(k))
    if not old or old["generation"] != revision:
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as handle:
            handle.write(encode(dict(schema="ssrtos-chip-1", generation=revision)))
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.replace(handle.name, pointer)
        finally:
            Path(handle.name).unlink(missing_ok=True)
    return dict(generation=revision, previous=old and old["generation"], changed=changed, part=row["part"],
                folder=str(versions / revision), files=row["files"])
