"""Build or review the pinless timer + internal CAN stale-state regression."""
import argparse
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
    require(len(groups) == 2 and all(len(g) == (2 if halted else 32) for g in groups)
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
        require(all(r == first for group in groups for r in group)
                and first[2:4] == [0x3003f, 5] and first[5:8] == [15, 2, 0]
                and first[13:] == [0, 5, 4], "unexpected pre-fix symptom")
    print("Reproduced before fix: three FAIL observations, generation 2, timer bits 0..4, frame 3")
    return original


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", choices=BOARDS)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.prepare or args.out:
        if not (args.prepare and args.out):
            parser.error("use --prepare BOARD --out NEW_FOLDER")
        return prepare(args.prepare, args.out)
    check_before()


if __name__ == "__main__":
    main()
