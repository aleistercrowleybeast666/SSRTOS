"""Read only the configured kernel-owned SSD1 publication. No target halt or write."""
import re
import struct

import swd


def plan(elf, image, hw, system):
    descriptor = image.get("debug_snapshot")
    if (not descriptor or descriptor.get("format") != "SSD1" or descriptor.get("read_only") is not True
            or system.get("mode") != "Standard" or not system.get("kernel", {}).get("mpu")
            or not system.get("services", {}).get("debug_snapshot") or hw.get("dcache")
            or hw.get("ram_bank", "Main") != "Main"):
        raise ValueError("SSD1 requires an enabled Standard MPU console on uncached primary SRAM")
    apps = system["apps"]
    count = sum(len(app.get("threads", [])) for app in apps)
    length = (16 + len(apps) * 4 + count * 16 + 80 + 1) * 4
    if not 1 <= count <= 16 or not 1 <= len(apps) <= 8 or length != descriptor["bytes"]:
        raise ValueError("invalid SSD1 configuration or length")
    base = swd.DEVICES[hw["mcu"]].ram
    address = swd.address_of(elf, "ss_arch_debug_snapshot", length, base, base + hw["ram_bytes"])
    if address != descriptor["address"]:
        raise ValueError("SSD1 allocation changed")
    return address, length


def commands(address, length, ranges):
    # Use a memory AP. Do not open GDB or run target-specific examination scripts.
    result = [f"dump_image part{i}.bin {addr:#x} {len(segment)}" for i, (addr, segment) in enumerate(ranges)]
    result += ['echo [format "SS_VTOR %08x" [ss_read 0xe000ed08 32]]']
    result += ['echo [format "SS_CFSR %08x" [ss_read 0xe000ed28 32]]']
    for i in range(4):
        result += [f"set generation [ss_read {address:#x} 32]",
                   f"dump_image snapshot{i}.bin {address:#x} {length}",
                   f'echo [format "SS_SEQ {i} %08x %08x" $generation [ss_read {address:#x} 32]]']
    return result


def collect(folder, log, length, ranges):
    for i, (_, segment) in enumerate(ranges):
        if (folder / f"part{i}.bin").read_bytes() != segment:
            raise ValueError("running Flash differs from verified ELF")
    if re.findall(r"(?m)^SS_VTOR ([0-9a-fA-F]{8})\s*$", log) != ["08000000"]:
        raise ValueError("unexpected vector table")
    status = re.findall(r"(?m)^SS_CFSR ([0-9a-fA-F]{8})\s*$", log)
    if len(status) != 1:
        raise ValueError("missing CFSR reading")
    reads = re.findall(r"(?m)^SS_SEQ ([0-3]) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8})\s*$", log)
    if [i for i, _, _ in reads] != list("0123"):
        raise ValueError("incomplete SSD1 capture")
    for i, before, after in reversed(reads):
        raw = (folder / f"snapshot{i}.bin").read_bytes()
        if len(raw) != length:
            raise ValueError("truncated SSD1 publication")
        seq, magic = struct.unpack_from("<II", raw)
        if (seq and not seq % 2 and int(before, 16) == seq == int(after, 16)
                and magic == 0x31445353 and struct.unpack_from("<I", raw, length - 4)[0] == seq):
            return dict(raw=list(raw), matched_elf=True, writes=False, halted_for_sampling=False,
                        generation=seq, vtor="0x08000000", cfsr=int(status[0], 16))
    raise ValueError("no committed SSD1 publication, call ss_service_debug_publish and retry")


def fetch(serial, model, folder, address, length, ranges):
    plan = swd.memory_command(serial, model, commands(address, length, ranges))
    log = swd.invoke(plan, cwd=folder, timeout=90)
    return collect(folder, log, length, ranges)
