"""Build or review the pinless timer + internal CAN stale-state regression."""
import argparse
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import json

import board_delta
from baseline import identity, replay, require

swd = replay.swd
HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixtures/controller"
BOARDS = {
    "f407ve": ("STM32F407VET6", "LQFP100", 16000000, 131072, "CAN1", "TIM2", 28),
    "g474rc": ("STM32G474RCT6", "LQFP64", 16000000, 98304, "FDCAN1", "TIM1", 25),
    "h743zi": ("STM32H743ZIT6", "LQFP144", 64000000, 524288, "FDCAN1", "TIM1", 25),
}


def prepare(board, dest):
    mcu, package, cpu, ram, can, timer, irq = BOARDS[board]
    hw = f'''version = 1
mcu = "{mcu}"
package = "{package}"
board = "SWD-HSI"
cpu_hz = {cpu}
flash_bytes = 131072
ram_bytes = {ram}
'''
    if can == "CAN1":
        # bxCAN synchronization uses RX even in silent loopback. No CAN TX pin.
        hw += '''
[pins]
PB8 = "CAN1_RX"

[[devices]]
name = "CAN1"
pins = ["PB8"]
irq = 20
settings = { init = 1, external = 0 }
'''
    else:
        hw += '''
[[devices]]
name = "FDCAN1"
settings = { init = 1, external = 0, rx_id = 291 }
'''
    hw += f'''
[[devices]]
name = "{timer}"
irq = {irq}
settings = {{ init = 1, internal_pwm = 1, period_us = 60000 }}
'''
    ids = f"""#ifndef __BOARD_IDS_H
#define __BOARD_IDS_H
#define TEST_CAN SS_DEVICE_{can}
#define TEST_TIMER SS_DEVICE_{timer}
#endif
"""
    system = (FIXTURE / "system.in").read_text("ascii").replace("@CAN@", can).replace("@TIM@", timer)
    dest.mkdir(parents=True, exist_ok=False)
    for file, text in [("hardware.toml", hw), ("system.toml", system), ("board_ids.h", ids)]:
        (dest / file).write_text(text, encoding="ascii", newline="\n")
    for source in ("worker.c", "supervisor.c", "controller.h"):
        shutil.copyfile(FIXTURE / source, dest / source)
    return dest

BEFORE = HERE / "validation/controller-before.json"


def validate_row(board, record, sdk, tools):
    """Require target identity and a completely regenerated project, even for a failure."""
    model, _, cpu, ram, *_ = BOARDS[board]
    row, extra, receipt, report = (record[k] for k in ("row", "extra", "flash", "report"))
    board_delta.verify_extra(row, extra)
    with tempfile.TemporaryDirectory() as tmp:
        fixture = prepare(board, Path(tmp) / board)
        sources = {p.name: board_delta.digest(p) for p in fixture.iterdir()}
    require(row["project"] == sources and identity(dict(sdk=sdk, project=sources)) == row["source"]["inputs"]
            and row["source"]["toolchain"] in tools and row["mode"] == "Protected"
            and extra["name"] == "bench_controller" and extra["rates"]["cpu_hz"] == cpu
            and extra["rates"]["source"] == "HSI" and not row["image"]["cache"]["data_requested"],
            "wrong SDK, toolchain, fixture or configuration")
    saved = {"f407ve": ("410fc241", "10076413", 512), "g474rc": ("410fc241", "20036469", 512),
             "h743zi": ("411fc271", "20036450", 2048)}
    require((receipt["cpuid"], receipt["idcode"], receipt["flash_kib_observed"]) == saved[board]
            and receipt["model"] == model and receipt["board"] == model + "@SWD-HSI"
            and receipt["config"] == row["config"] and receipt["elf"] == row["elf"] == report["elf"]
            and receipt["verified"] is True and receipt["artifact"] == "PASS" and "probe" not in receipt
            and receipt["rdp"] == "aa" and receipt["write_protection"] is False
            and receipt["mode"] == "Protected" and receipt["lean_theorems"] == extra["theorems"],
            "different target or unverified artifact")
    segments = [(int(a, 0), n) for a, n in receipt["segments"]]
    require(all(0x08000000 <= a < a + n <= 0x08020000 for a, n in segments)
            and sum(n for _, n in segments) == row["image"]["flash"] + record["segment_padding"]
            and 0 <= record["segment_padding"] < 64, "bad flash range")
    info = report["info"]
    top = swd.DEVICES[model].ram + ram
    require(info["vtor"] == "0x8000000" and info["systick_load"] == cpu // 500 - 1
            and info["cfsr"] == 0 and info["matched_elf"] is True and not int(info["ccr"], 0) & 0x30000
            and info["hsi_field"] is True and report["address"] == top - 32768, "sampling conditions")
    groups = report["groups"]
    halted = info["halted_for_snapshots"]
    require(len(groups) == 2 and all(2 <= len(g) <= (2 if halted else 32) for g in groups)
            and info["halted_before_sampling"] is halted, "incomplete groups")
    for group in groups:
        for r in group:
            require(len(r) == 16 and all(type(x) is int and 0 <= x <= 0xffffffff for x in r)
                    and r[:2] == [0x53435431, 1] and 120 <= r[8] < 140 and r[9] == record["udf_pc"]
                    and any(a <= r[9] <= a + n - 2 for a, n in segments if a == 0x801e000)
                    and r[9] % 2 == 0 and top - 8192 <= r[10] <= top - 32 and r[10] % 8 == 0
                    and r[11:13] == [0x10000, 0xfffffffd], "unconfirmed application fault")
    return groups


def check_before():
    ref = replay.read(board_delta.BUILDS)
    original = replay.read(BEFORE)
    require(original["schema"] == "ssrtos-controller-before-1" and original["result"] == "FAIL"
            and original["runs"].keys() == BOARDS.keys(), "missing original regression")
    for board, record in original["runs"].items():
        groups = validate_row(board, record, ref["sdk"], ref["tools"])
        first = groups[0][0]
        # Bit 5 and the old frame number in bits 16..23 identify the stale
        # loopback. Bits 0..4 indicate all five timer fields differed.
        require(all(len(g) == (2 if record["report"]["info"]["halted_for_snapshots"] else 32) for g in groups)
                and all(r == first for group in groups for r in group)
                and first[2:4] == [0x3003f, 5] and first[5:8] == [15, 2, 0]
                and first[13:] == [0, 5, 4], "unexpected pre-fix symptom")
    print("Reproduced before fix: three FAIL observations, generation 2, timer bits 0..4, frame 3")
    return original


AFTER = HERE / "validation/controller-recovery.json"


def check_progress(report):
    groups = report["groups"]
    info = report["info"]
    halted = info["halted_for_snapshots"]
    attempts = 2 if halted else 32
    require(len(groups) == len(info["publication_checks"]) == 2, "missing independent group")
    last = None
    for counts, rows in zip(info["publication_checks"], groups):
        require(counts == dict(attempts=attempts, stable=len(rows)) and 2 <= len(rows) <= attempts,
                "bad publication count")
        for row in rows:
            n = row[3]
            require(n > 9 and row[2] == 0 and 20 <= row[4] - (n - 1) * 40 < 40
                    and row[5:8] == [255, 4, n] and row[13:] == [n - 8, n, n],
                    "incomplete cleanup, reuse or wrong window")
            if last is not None:
                require(row == last or (n > last[3] and row[8:13] == last[8:13]),
                        "unstable fault record or lost progress")
            last = row
    first, later = (g[-1] for g in groups)
    require(later[3] > first[3], "no post-recovery progress")
    return first[3], later[3]


def check_case(board, record, original, sdk, tools):
    validate_row(board, record, sdk, tools)
    require(all(record["row"][f] == original["row"][f] for f in ("config", "mode", "project"))
            and record["row"]["elf"] != original["row"]["elf"]
            and record["row"]["source"]["toolchain"] == original["row"]["source"]["toolchain"]
            and record["extra"]["rates"] == original["extra"]["rates"]
            and record["report"]["utc"] > record["flash"]["observed_utc"] > original["report"]["utc"],
            "wrong board comparison or sample order")
    return check_progress(record["report"])


def check(data, sdk, negative=False):
    before = check_before()
    ref = replay.read(board_delta.BUILDS)
    require(data["schema"] == "ssrtos-controller-recovery-1" and data["before"] == identity(before)
            and data["runs"].keys() == BOARDS.keys() and data["sdk"] == identity(sdk), "bad trial set")
    rejected = 0
    for board, record in data["runs"].items():
        def validate(copy):
            return check_case(board, copy, before["runs"][board], sdk, ref["tools"])
        print(board, "rounds", validate(record))
        if negative:
            for pos, value in [(2, 0x3003f), (4, 0), (5, 0x7f), (6, 3), (7, 0), (9, 0),
                               (10, 0), (11, 0), (12, 0), (13, 0), (14, 0), (15, 0)]:
                bad = deepcopy(record)
                bad["report"]["groups"][0][0][pos] = value
                try:
                    validate(bad)
                except ValueError:
                    rejected += 1
                else:
                    raise ValueError("accepted corrupt controller report")
    if negative:
        print("rejected", rejected, "altered controller samples")


def verify_copy(board, folder, sdk):
    record = replay.read(AFTER)["runs"][board]
    folder = folder.resolve(strict=True)
    row, extra, tools, actual = board_delta.inspect(folder, verify=True)
    ref = replay.read(board_delta.BUILDS)
    require(actual == sdk and tools == ref["tools"][row["source"]["toolchain"]],
            "different SDK or toolchain")
    old = record["extra"]
    board_delta.relocate.compare(board, record["row"], row, old["route"], extra["route"])
    require(extra == {**old, "route": extra["route"]}, "changed configuration")
    out = folder / ".ss/build"
    ranges = swd.flash_ranges((out / "firmware.elf").read_bytes(), BOARDS[board][0], 131072)
    replay.guard.check_instruction(record["udf_pc"], ranges)
    require([[hex(a), len(raw)] for a, raw in ranges] == record["flash"]["segments"],
            "different load sections")
    return out, ranges


def observe(board, out, ranges, probe, sdk):
    """Observe an already flashed fixture. No reset, writes or programming."""
    from datetime import datetime, timezone
    saved = replay.read(AFTER)["runs"][board]
    image = replay.read(out / "image.json")
    model = BOARDS[board][0]
    core = swd.confirm_core(probe, model)
    require(all(saved["flash"][k] == v for k, v in core.items()), "different CPU revision")
    with tempfile.TemporaryDirectory() as tmp:
        address = swd.application_symbol(out, Path(tmp), image, "supervisor", "s_bench_report", 64)
        require(address == saved["report"]["address"], "incorrect report address")
        info, groups = swd.read_status(probe, model, address, 16, 1.15, ranges, Path(tmp),
                                       halt_check=board != "h743zi", phase_scan=True, bracket_commit=True)
        result = dict(elf=saved["row"]["elf"], info=info, address=address, groups=groups,
                      utc=datetime.now(timezone.utc).isoformat())
    data = dict(saved, report=result)
    first = replay.read(BEFORE)["runs"][board]
    print("new progress", check_case(board, data, first, sdk, replay.read(board_delta.BUILDS)["tools"]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", choices=BOARDS)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--negative", action="store_true")
    parser.add_argument("--project", type=Path, help="built fixture to verify")
    parser.add_argument("--board", choices=BOARDS)
    parser.add_argument("--probe", help="optional sampling, pauses F407/G474 for both groups")
    args = parser.parse_args()
    if args.prepare:
        if not args.out or args.project or args.board or args.probe or args.negative:
            parser.error("use --prepare BOARD --out NEW_FOLDER alone")
        return prepare(args.prepare, args.out)
    if bool(args.board) != bool(args.project) or bool(args.probe) != bool(args.out) or (
            args.probe and (not args.project or args.out.exists() or not args.out.parent.is_dir())):
        parser.error("use --board with --project, add --probe and a new --out file to sample")
    import revision
    sdk = revision.current_sdk()
    check(replay.read(AFTER), sdk, args.negative)
    if args.project:
        folder, ranges = verify_copy(args.board, args.project, sdk)
        print("verified firmware")
        if args.probe:
            result = observe(args.board, folder, ranges, args.probe, sdk)
            with args.out.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(result, stream, sort_keys=True)
                stream.write("\n")


if __name__ == "__main__":
    main()
