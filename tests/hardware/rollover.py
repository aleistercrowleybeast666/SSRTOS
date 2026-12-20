"""Witness one natural TIM5 wrap on an already verified quota fixture.

This read-only extension does not program, halt or configure the target.
It requires an earlier matched-ELF observation from the same probe and
checks that the board kept publishing complete supervisor generations.
"""
import argparse
import json
from pathlib import Path
import re
import time
import swd

PROFILES = {"STM32F407VET6": (16_000_000, 0x20014000),
            "STM32G474RCT6": (16_000_000, 0x2000c000),
            "STM32H743ZIT6": (64_000_000, 0x24074000)}


def sample(probe, model, address, identity):
    # A changing producer can momentarily have no committed report.
    for _ in range(6):
        log = swd.invoke(swd.memory_command(probe, model, [
            'echo [format "SS_COUNT %08x" [ss_read 0x40000c24 32]]',
            f'echo "SS_STATUS [read_memory {address:#x} 32 8]"',
            'echo [format "SS_FAULT %08x" [ss_read 0xe000ed28 32]]',
        ], core_only=True))
        if "SS_CORE " + identity not in log or "SS_FAULT 00000000" not in log:
            raise ValueError("target mismatch or unexpected CFSR")
        found = re.search(r"(?m)^SS_STATUS ([0-9a-fA-Fx ]+)", log)
        counter = re.search(r"(?m)^SS_COUNT ([0-9a-fA-F]+)", log)
        if not found or not counter:
            continue
        row = [int(v, 0) for v in found.group(1).split()]
        if len(row) == 8 and row[:3] == [0x53535131, 1, 0] and row[5:7] == [3, 8] and row[3] == row[7]:
            return dict(count=int(counter.group(1), 16), rounds=row[3], tick=row[4],
                        utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    raise ValueError("no coherent supervisor report")


def replay(report):
    hz = PROFILES[report["model"]][0]
    a, b = report["before"], report["after"]
    dt = (b["count"] - a["count"]) & 0xffffffff
    for row in (a, b):
        if not (0 < row["rounds"] and 80 <= row["tick"] - (row["rounds"]-1)*100 < 100):
            raise ValueError("out-of-window supervisor")
    if not (0 <= b["count"] < a["count"] <= 0xffffffff and 0 < dt < 0x80000000
            and a["rounds"] < b["rounds"] and report["result"] == "PASS"
            and abs((b["tick"] - a["tick"]) * (hz // 500) - dt) < hz // 2):
        raise ValueError("no continuous progress across the observed wrap")


def measure(folder):
    p, o = (json.loads((folder / (name + ".json")).read_bytes()) for name in ("flash", "observe"))
    if (not p["verified"] or not o["matched_elf"] or o["result"] != "PASS" or o["test"] != "bench_quota"
            or not all(p[k] == o[k] for k in ("probe", "model", "cpuid", "idcode", "elf", "board"))):
        raise ValueError("need a verified quota program and observation")
    model = p["model"]
    hz, address = PROFILES[model]
    if address != int(o["status_address"], 16):
        raise ValueError("unexpected RAM publication address")
    def read():
        return sample(p["probe"], model, address, p["cpuid"] + " " + p["idcode"])
    first = read()
    wait = (2**32 - first["count"]) / hz
    print(model, "next expected wrap in about", round(wait, 1), "s", flush=True)
    if wait > 8:
        time.sleep(wait - 8)
    before = read()
    if before["count"] < first["count"]:
        before = first
    time.sleep(max(1, (2**32 - before["count"]) / hz + 3))
    after = read()
    result = dict(model=model, elf=p["elf"], before=before, after=after, result="PASS",
                  frequency_measured=False, counter="TIM5_CNT", halted_for_wrap=False)
    replay(result)
    with (folder / "wrap.json").open("x", encoding="utf-8") as fh:
        json.dump(result, fh, sort_keys=True, indent=2)
    print(model, before["count"], after["count"], "PASS", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    options = parser.parse_args()
    measure(options.folder)
