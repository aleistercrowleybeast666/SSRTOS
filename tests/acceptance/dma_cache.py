"""B49. Offline by default. Live sampling requires a known, already flashed H743 image."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile

import board_delta
from baseline import identity, replay, require

swd = replay.swd
HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixtures/h743_dma"
RECORD = HERE / "validation/h743-dma.json"
MCU = "STM32H743ZIT6"
# UDF #0 in Dma_Exercise and Supervisor_CheckFault entry in the reviewed ELF.
PC = 0x0801E2D0
CHECK = 0x0801C24C
STAGE = 0x240004C0
REGISTERS = {
    "CCR": 0xE000ED14, "CFSR": 0xE000ED28, "USART2_CR3": 0x40004408,
    "DMA1_LISR": 0x40020000, "S0CR": 0x40020010, "S0NDTR": 0x40020014,
    "S0PAR": 0x40020018, "S0M0AR": 0x4002001C, "DMAMUX_C0CR": 0x40020800,
    "NVIC_ISPR0": 0xE000E200,
}


def check_pair(pair, elf):
    """Halt at two program points in a separate boot. DMA can advance while halted."""
    require(pair["elf"] == elf and pair["matched"] is True and pair["reset"] is True,
            "unmatched breakpoint run")
    for key, expected in (("active", PC), ("cancelled", CHECK)):
        r = pair[key]
        require(set(r) == set(REGISTERS) | {"pc"} and r["pc"] == expected
                and all(type(x) is int and 0 <= x <= 0xffffffff for x in r.values()),
                "not the reviewed breakpoint")
        require(r["CCR"] & 0x30000 == 0x30000 and r["CFSR"] == 0 and r["S0PAR"] == 0x40004428
                and r["S0M0AR"] == STAGE and r["DMAMUX_C0CR"] == 44,
                "unexpected cache state, fault status or route")
    a, b = pair["active"], pair["cancelled"]
    require(a["USART2_CR3"] & 0x80 and a["S0CR"] == 0x457 and not a["DMA1_LISR"] & 0x2d
            and 0 < b["S0NDTR"] <= a["S0NDTR"] <= 64, "missing interrupted transfer")
    require(b["USART2_CR3"] & 0x80 == 0 and b["S0CR"] == 0x440 and b["DMA1_LISR"] & 0x3d == 0
            and b["NVIC_ISPR0"] & (1 << 11) == 0, "request, stream, flag or interrupt left live")
    require(pair["payload"] == [0x51a70004, *([0] * 14), 0xfffffffb], "pre-fault DMA payload")


def check_progress(report, elf):
    require(report["elf"] == elf, "observation from another image")
    info, groups = report["info"], report["groups"]
    require(info["matched_elf"] is True and info["hsi_field"] is True and info["cfsr"] == 0
            and int(info["rcc_cfgr_raw"], 0) & 56 == 0 and int(info["ccr"], 0) & 0x30000 == 0x30000
            and info["vtor"] == "0x8000000" and info["systick_load"] == 127999
            and info["halted_before_sampling"] is False and info["halted_for_snapshots"] is False,
            "unexpected CPU or sampling state")
    require(len(groups) == len(info["publication_checks"]) == 2, "missing SWD group")
    last = None
    for count, rows in zip(info["publication_checks"], groups):
        require(count == dict(attempts=32, stable=len(rows)) and 2 <= len(rows) <= 32,
                "unconfirmed SWD group")
        for row in rows:
            require(len(row) == 16 and all(type(w) is int and 0 <= w <= 0xffffffff for w in row),
                    "not a two-line packet")
            n, tick = row[3:5]
            require(n >= 12 and row[:4] == [0x53434431, 0xff, 0, n]
                    and 20 <= tick - (n - 1) * 80 < 80 and row[5:8] == [(n - 8) // 2, (n - 7) // 2, n]
                    and row[15] == n, "checks, frame or completion counters")
            require(row[8] == 0x01000006 and 240 <= row[9] < 260 and row[10] == PC
                    and 0x2407e000 <= row[11] <= 0x2407ffe0 and row[11] % 8 == 0
                    and row[12:15] == [0x10000, 0, 0xfffffffd], "wrong saved fault frame")
            if last is not None:
                require(row == last or (n > last[3] and row[8:15] == last[8:15]),
                        "changed saved fault, regression or split publication")
            last = row
    first, later = (g[-1] for g in groups)
    require(all(later[i] > first[i] for i in (3, 4, 5, 6)), "no progress in both completion paths")
    return [x[3:7] for x in (first, later)]


def check_build(data, *, sdk=None):
    ref = replay.read(board_delta.BUILDS)
    row, extra, flash = data["row"], data["extra"], data["flash"]
    board_delta.verify_extra(row, extra)
    fixture = {p.name: board_delta.digest(p) for p in FIXTURE.iterdir() if p.is_file()}
    require(row["project"] == fixture and identity(dict(project=fixture, sdk=ref["sdk"] if sdk is None else sdk)) ==
            row["source"]["inputs"] and row["source"]["toolchain"] in ref["tools"]
            and row["mode"] == "Protected" and extra["name"] == "bench_cached_dma",
            "project, mode, toolchain or SDK mismatch")
    require(extra["rates"]["cpu_hz"] == 64000000 and extra["rates"]["source"] == "HSI"
            and row["image"]["cache"] == dict(compiled=True, data_requested=True, hardware_status="UNKNOWN",
                                              instruction_requested=True), "unexpected H743 build")
    require(flash["model"] == MCU and flash["board"] == MCU + "@SWD-HSI" and flash["verified"] is True
            and flash["artifact"] == "PASS" and flash["elf"] == row["elf"] and flash["config"] == row["config"]
            and flash["mode"] == "Protected" and flash["lean_theorems"] == extra["theorems"]
            and flash["rdp"] == "aa" and flash["write_protection"] is False and "probe" not in flash
            and flash["cpuid"] == "411fc271" and flash["idcode"] == "20036450"
            and flash["flash_kib_observed"] == 2048, "unverified flash or wrong target")
    segs = flash["segments"]
    require(sum(n for a, n in segs) == row["image"]["flash"] + data["segment_padding"]
            and data["segment_padding"] == 12
            and all(0x8000000 <= int(a, 0) < int(a, 0) + n <= 0x8020000 for a, n in segs)
            and data["stage"] == dict(address=STAGE, alignment=32, bytes=64, coherency_required=True),
            "flash or staging range")


def check(data, *, sdk=None):
    require(data["schema"] == "ssrtos-h743-cache-1", "wrong record type")
    check_build(data, sdk=sdk)
    elf = data["row"]["elf"]
    check_pair(data["pair"], elf)
    primary = check_progress(data["report"], elf)
    repeat = data["repeat"]
    require(repeat["core"] == {k: data["flash"][k] for k in ("cpuid", "idcode")},
            "repeat on another core")
    check_pair(repeat["pair"], elf)
    second = check_progress(repeat["report"], elf)
    require(data["report"]["utc"] < data["pair"]["utc"] < repeat["report"]["utc"] <
            repeat["pair"]["utc"], "sampling order is not independent")
    return primary, second


def compare_project(data, project):
    project = project.resolve(strict=True)
    row, extra, tools, sdk = board_delta.inspect(project, verify=True)
    import revision
    ref = revision.active()
    require(sdk == ref["sdk"] and tools == ref["tools"][row["source"]["toolchain"]],
            "different tools or SDK")
    old = ref["extra"][revision.CACHE]
    current = ref["runs"][revision.CACHE]
    require(data["row"]["elf"] == current["elf"], "changed cache fixture")
    board_delta.relocate.compare("B49", current, row, old["route"], extra["route"])
    require({**old, "route": extra["route"]} == extra, "different build")
    out = project / ".ss/build"
    ranges = swd.flash_ranges((out / "firmware.elf").read_bytes(), MCU, 131072)
    replay.guard.check_instruction(PC, ranges)
    require([[hex(a), len(payload)] for a, payload in ranges] == data["flash"]["segments"]
            and replay.read(out / "image.json")["flash"]["segment_padding_bytes"] == data["segment_padding"]
            and replay.read(out / "image.json")["dma_staging"] == data["stage"], "unmatched load map")
    return ranges


def sample_pair(serial, ranges, elf, temp):
    """Read-only SWD plus reset and hardware breakpoints. No erase, flash or option writes."""
    code = [*swd.identity(MCU)]
    for i, (addr, payload) in enumerate(ranges):
        (temp / f"load{i}.bin").write_bytes(payload)
        code.append(f"verify_image load{i}.bin {addr:#x} bin")
    code.extend(["reset halt", f"bp {PC:#x} 2 hw", f"bp {CHECK:#x} 2 hw"])
    regs = " ".join(f"[ss_read {addr:#x} 32]" for addr in REGISTERS.values())
    for point in ("active", "cancelled"):
        code.extend(["resume", "wait_halt 3500", f'echo "SS_{point} [reg pc] {regs}"'])
        if point == "active":
            code.append(f'echo "SS_payload [read_memory {STAGE:#x} 32 16]"')
    cmd = swd.interface(serial, 1000) + ["-f", "target/" + swd.DEVICES[MCU].target + ".cfg",
           "-c", "; ".join(["init", *swd.identity(MCU, core_only=True), "halt 3000",
                            "set err [catch {" + "; ".join(code) + "} why]",
                            f"catch {{rbp {PC:#x}}}", f"catch {{rbp {CHECK:#x}}}",
                            "resume", "if {$err} {error $why}", "shutdown"])]
    log = swd.invoke(cmd, cwd=temp, timeout=30, retry_examine=True)
    result = dict(elf=elf, matched=True, reset=True, utc=datetime.now(timezone.utc).isoformat())
    for name in ("active", "cancelled", "payload"):
        line, = re.findall(rf"^SS_{name} (.+)$", log, re.M)
        nums = [int(x, 16) for x in re.findall("0x[0-9a-fA-F]+", line)]
        result[name] = nums if name == "payload" else dict(zip(["pc", *REGISTERS], nums, strict=True))
    check_pair(result, elf)
    return result


def live(data, serial, ranges, output):
    """Do not reuse the original flash receipt for another session."""
    flash = data["flash"]
    device = swd.confirm_core(serial, MCU)
    require(all(device[k] == flash[k] for k in device), "different core or revision")
    with tempfile.TemporaryDirectory() as tmp:
        info, groups = swd.read_status(serial, MCU, STAGE, 16, 1.25, ranges, Path(tmp),
                                       phase_scan=True, bracket_commit=True)
        report = dict(info=info, groups=groups, elf=flash["elf"], utc=datetime.now(timezone.utc).isoformat())
        progress = check_progress(report, flash["elf"])
        pair = sample_pair(serial, ranges, flash["elf"], Path(tmp))
    with output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(dict(core=device, report=report, pair=pair), out, sort_keys=True)
        out.write("\n")
    print("new observations", progress)


def negative(data):
    tests = [
        ("repeat.pair.cancelled.S0CR", 0x441), ("repeat.core.idcode", "0"),
        ("flash.verified", False), ("flash.config", "f" * 64), ("row.mode", "Standard"),
        ("stage.address", STAGE + 4), ("pair.active.S0CR", 0x456), ("pair.active.S0NDTR", 0),
        ("pair.cancelled.S0NDTR", 0), ("pair.cancelled.CCR", 0x50200),
        ("pair.cancelled.USART2_CR3", 128), ("pair.cancelled.S0CR", 0x441),
        ("pair.cancelled.NVIC_ISPR0", 1 << 11), ("pair.cancelled.DMA1_LISR", 0x20),
        ("pair.active.DMAMUX_C0CR", 43), ("pair.active.S0M0AR", STAGE + 32),
        ("pair.payload.15", 0), ("report.info.ccr", "0x60200"), ("report.info.cfsr", 0x10000),
        ("report.info.halted_for_snapshots", True), ("report.elf", "a" * 64),
        ("report.groups.0.1.1", 0x7f), ("report.groups.1.2.2", 1), ("report.groups.1.0.5", 0),
        ("report.groups.1.0.6", 0), ("report.groups.0.1.8", 6), ("report.groups.1.0.9", 239),
        ("report.groups.0.1.10", PC + 2), ("report.groups.1.0.11", 0),
        ("report.groups.1.0.15", 3), ("report.groups.1", [data["report"]["groups"][0][-1]] *
                                       len(data["report"]["groups"][1])),
    ]
    for path, value in tests:
        other = deepcopy(data)
        obj = other
        fields = [int(x) if x.isdecimal() else x for x in path.split(".")]
        for name in fields[:-1]:
            obj = obj[name]
        obj[fields[-1]] = value
        try:
            check(other)
        except ValueError:
            continue
        raise ValueError("accepted changed " + path)
    return len(tests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, help="already built copy of fixtures/h743_dma")
    parser.add_argument("--negative", action="store_true")
    parser.add_argument("--probe", help="CMSIS-DAP identity for optional reset and SWD sampling")
    parser.add_argument("--confirm-reset", help="full SHA256 of the approved ELF to reset and sample")
    parser.add_argument("--out", type=Path, help="new receipt path for live sampling")
    args = parser.parse_args()
    data = replay.read(RECORD)
    print("B49 H743 Protected USART2 TX, [round, tick, success, timeouts]", check(data))
    if args.negative:
        print("rejected", negative(data), "altered observations")
    if args.project:
        ranges = compare_project(data, args.project)
        print("verified project and UDF")
    if any(x is not None for x in (args.probe, args.confirm_reset, args.out)):
        if not (args.project and args.probe and args.confirm_reset == data["row"]["elf"]
                and args.out and not args.out.exists() and args.out.parent.is_dir()):
            parser.error("sampling requires --project, --probe, --confirm-reset ELF_SHA256 and new --out")
        live(data, args.probe, ranges, args.out)


if __name__ == "__main__":
    main()
