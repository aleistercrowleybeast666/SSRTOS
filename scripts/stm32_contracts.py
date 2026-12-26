"""Offline comparison of pin-free driver configurations in the STM32 preview.

Keep these claims separate from both starter binaries and on-board results.
The D8 fixture is the historical input, including the G474 RC memory profile.
"""
from copy import deepcopy
from hashlib import sha256
import json

import stm32_reference as ref
from stm32_reference import ROOT, LAB, require

CASES = ("device", "dma_recovery", "stepped", "adc_window")
BOARDS = {"STM32F4": "f407ve", "STM32G4": "g474rc", "STM32H7": "h743zi"}
HISTORY = ROOT/"tests/acceptance/checkpoints/D8.json"
BASE = ROOT/"tests/acceptance/validation/reference-builds.json"
RETEST = ROOT/"tests/acceptance/validation/device-reruns.json"
RETESTED = {"f407ve-stepped"} | {b+"-adc_window" for b in BOARDS.values()}
RECEIPT = LAB/"reference-drivers.json"


def files_for(case):
    return {"bindings.rs", "devices.json", "link.ld", "partitions.json", "resolved.json",
            "services.json", "timing.json", ".generated"} | {
                f"app_{i}/{name}" for i in range(3 if case == "device" else 2)
                for name in ("app.ld", "config.rs", "ss_config.h")}


def inputs():
    pin = ref.pinned()
    paths = [HISTORY, BASE, RETEST, LAB/"reference_drivers.py", ROOT/"scripts/stm32_contracts.py",
             ROOT/"tests/acceptance/replay.py", *(ROOT/"tests/hardware"/name for name in (
                 "prepare.py", "guard.py", "stepped.py", "adc_window.py"))]
    return {**{k: pin[k] for k in ("cli", "sdk", "silicon", "variants", "table", "policy")},
            **{p.relative_to(ROOT).as_posix(): ref.sha(p) for p in paths}}


def tag(resolved):
    # Keep the actual serialized key order used by ss-config, checked against
    # the D8 configuration and the emitted SSCFG01 bytes for every run.
    blob = json.dumps(resolved, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return sha256(blob.encode()).hexdigest()


def replace_identity(original, row):
    copy = deepcopy(original)
    copy["hardware"].update(mcu=row["part"], package=row["package"])
    return copy


def validate(resolved, row, group, case):
    hw = resolved["hardware"]
    cfg = resolved["system"]
    require(hw["mcu"] == row["part"] and hw["package"] == row["package"]
            and hw["board"] == "SWD-HSI" and hw["cpu_hz"] == row["clock_hz"]
            and hw["flash_bytes"] == 131072 <= row["code_bytes"] and hw["ram_bank"] == "Main"
            and hw["ram_bytes"] == row["ram_bytes"] and not hw["icache"] and not hw["dcache"]
            and not hw["pins"] and not hw["external"], "different target or external pin use")
    require(row["native"] is True and group["kind"] == "common"
            and row["budget_timer"] == ["TIM5", 50] and cfg["mode"] == "Protected"
            and cfg["name"] == "bench_"+case and cfg["kernel"]["tick_hz"] == 500
            and all(cfg["kernel"][key] is True for key in ("mpu", "enforce_permissions", "recovery"))
            and len(cfg["apps"]) == (3 if case == "device" else 2) and cfg["build"] == dict(opt="0", lto=False, lean=True, impact=True),
            "different protection or build contract")
    names = [d["name"] for d in hw["devices"]]
    require(names and len(set(names)) == len(names) and set(names) <= set(group["shared"])
            and "TIM5" not in names and all(not d["pins"] for d in hw["devices"]),
            "controller missing, duplicated, external or reserved")


def binding(key, historical, rebuilt, retry, config):
    old, obs = historical["program"], historical["observation"]
    require(old["config"] == config == rebuilt["config"] and old["verified"] is True and
            old["artifact"] == obs["result"] == "PASS" and old["mode"] == obs["mode"] == "Protected"
            and old["status"] == obs["status"] == "PROTECTED" and obs["matched_elf"] is True
            and ref.digest(old["elf"]) and obs["elf"] == old["elf"]
            and obs["test"] == "bench_" + key.split("-", 1)[1] and obs["delta"]["rounds"] > 0,
            "unmatched original fixture "+key)
    result = dict(configuration=config, original=old["elf"], rounds=obs["delta"]["rounds"],
                  fixture=ref.identity(rebuilt["project"]))
    if key in RETESTED:
        p, o = retry["program"], retry["observation"]
        require(retry["source"]["project"] == rebuilt["project"]
                and p["config"] == config and p["model"] == old["model"]
                and p["elf"] != old["elf"] and p["elf"] == o["elf"] and ref.digest(p["elf"])
                and o["result"] == p["artifact"] == "PASS" and o["matched_elf"] is True
                and p["verified"] is True and p["mode"] == o["mode"] == "Protected"
                and o["test"] == obs["test"] and o["delta"]["rounds"] > 0, "driver retest mismatch")
        result.update(retest=p["elf"], retest_rounds=o["delta"]["rounds"])
    return result


def verify(record, mapping, index):
    require(record["schema"] == 1 and record["inputs"] == inputs() and record["status"] == "PASS"
            and record["physical"] == "NOT RUN" and record["compiled"] is False, "driver report scope")
    wanted = {k for k, r in mapping.items() if r["kind"] == "common"}
    parts = record["parts"]
    raw = json.loads(HISTORY.read_bytes())["runs"]
    rebuilt = json.loads(BASE.read_bytes())["runs"]
    retry = json.loads(RETEST.read_bytes())
    anchors = record["fixtures"]
    require(parts.keys() == wanted and anchors.keys() == raw.keys() ==
            {b+"-"+c for b in BOARDS.values() for c in CASES}
            and RETESTED == raw.keys() & retry.keys(), "incomplete driver or sample set")
    for key, original in anchors.items():
        base = original["resolved"]
        require(base["hardware"]["mcu"] == raw[key]["program"]["model"]
                and binding(key, raw[key], rebuilt[key], retry.get(key), tag(base)) == original["history"]
                and set(original["files"]) == files_for(key.split("-", 1)[1])
                and all(map(ref.digest, original["files"].values())),
                "generated fixture mismatch "+key)
    unique = set()
    for chip in sorted(wanted):
        item = parts[chip]
        row = index[chip]
        require(set(item) == set(CASES), "missing or extra driver case "+chip)
        for case in CASES:
            key = BOARDS[row["family"]]+"-"+case
            base = anchors[key]
            resolved = replace_identity(base["resolved"], row)
            validate(resolved, row, mapping[chip], case)
            token = tag(resolved)
            require(token not in unique and item[case] == [token, ref.identity(base["files"])],
                    "driver configuration or generator mismatch "+chip+" "+case)
            unique.add(token)
    return parts
