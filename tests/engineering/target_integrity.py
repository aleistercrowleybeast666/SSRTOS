"""Offline Tier B consistency checks for target geometry and local pack identity."""
from argparse import ArgumentParser
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from arm_fixture import ROOT, need, sha
from tier_b_lab import CLI as EXE, DB
from vendor_cubemx_hal_ll import PACK_F4, PACK_F1


def run(*args):
    p = subprocess.run([EXE, *args, "--json"], cwd=ROOT, capture_output=True, timeout=120)
    result = json.loads(p.stdout)
    need(result["ok"] == (p.returncode == 0), "exit code / result mismatch")
    return result


def exercise(work, before):
    results = {}
    def record(key, allowed, result):
        observed = result["ok"]
        results[key] = {"expected": allowed, "allowed": observed,
                        "verdict": "PASS" if allowed == observed else "FAIL"}

    def new(dest, part, *args):
        return run("new", work/dest, "minimal", "--shared-sdk", "--mcu", part, "--db", DB, *args)

    part = "STM32F446RET6"
    header = PACK_F4 / "Drivers/CMSIS/Device/ST/STM32F4xx/Include"
    current = work/"target_a"
    record("f446", True, new(current.name, part, "--pack", PACK_F4))
    record("wrong_pack", False, new("stale_pack", part, "--pack", PACK_F1))
    record("missing_pack", False, new("missing", part, "--pack", work/"none"))
    for k, h, expected in [("exact", "stm32f446xx.h", True), ("sibling", "stm32f407xx.h", False)]:
        record("header_"+k, expected, new("hdr_"+k, part, "--header", header/h))
    record("no_header", False, new("hdr_absent", part, "--header", work/"not-present.h"))
    hw = current/"hardware.toml"
    source = hw.read_text(encoding="utf8")
    def mutate(field, value):
        edited, count = re.subn(r"^"+field+r"\s*=.*$", field+" = "+value, source, flags=re.M)
        need(count == 1 and source != edited, "invalid fixture "+field)
        return edited

    for case, field, value in [
        ("stale_other_series", "mcu", '"STM32L476RGT6"'),
        ("stale_density", "mcu", '"STM32F446RCT6"'),
        ("stale_package", "package", '"LQFP100"'),
        ("stale_family", "family", '"STM32L4"'),
        ("stale_series", "series", '"stm32l4xx"'),
        ("stale_define", "cmsis_define", '"STM32F407xx"'),
        ("stale_cpu", "cpu", '"cortex-m7"'),
        ("stale_capacity", "ram_max_bytes", "1048576"),
        ("stale_irq", "irq_count", "17"),
        ("misaligned_table", "flash_base", "0x08000100"),
    ]:
        entry = mutate(field, value)
        if case == "stale_cpu":
            entry = entry.replace("fpv4-sp-d16", "fpv5-d16")
        hw.write_text(entry, encoding="utf8")
        record(case, False, run("validate", current))
    hw.write_text(source, encoding="utf8")
    record("restored", True, run("validate", current))
    for name in ["TIM2", "USART2", "TIM99", "USART99", "GPIOK"]:
        record("attach_"+name, name in ("TIM2", "USART2"), run(
            "vendor", current, "--owner", "blink", "--pack", PACK_F4, "--select", name+"=LL"))
    need(hw.read_text(encoding="utf8") == source, "vendor preview changed target")
    if not before:
        for sample, pack, valid in [("exact", PACK_F4, True), ("wrong", PACK_F1, False)]:
            result = run("assess", "--mcu", part, "--db", DB, "--pack", pack)
            d = result.get("data") or {}
            need(result["ok"] and d["adapter"] == valid, sample)
            if valid:
                need(d["target"]["target"]["profile_sha256"] in source, "profile not bound")
            else:
                need(d.get("inventory_error"), "missing pack diagnostic")
        for ref in ("STM32F407VETx", "stm32f407vet6"):
            result = run("assess", "--mcu", ref)
            need(result["data"]["tier"] == "native_reviewed", "changed adapter")
            made = new(ref, ref)
            need(made["ok"] and 'mcu = "STM32F407VET6"' in (work/ref/"hardware.toml").read_text(), ref)
        need(not new("ignored", "STM32F407VET6", "--pack", PACK_F1)["ok"], "ignored native pack")
        need(not new("ambiguous", part, "--header", header, "--pack", PACK_F4)["ok"], "two sources")
        need(not new("small", "STM32L011F4P6")["ok"], "2 KiB RAM")
        small = run("assess", "--mcu", "STM32L011F4P6", "--db", DB)["data"]
        need(small["recognized"] and not small["adapter"] and "SS203" in str(small["standard"]), "2 KiB reason")
        for mcu, base, kib in [("STM32F328C8T6", 0x20000000, 12), ("STM32U575ZIT6", 0x20000000, 768),
                               ("STM32H7S3Z8T6", 0x24020000, 128)]:
            t = run("assess", "--mcu", mcu, "--db", DB)["data"]["target"]["target"]
            need(t["ram_base"] == base and t["ram_max_bytes"] == kib*1024, "RAM region "+mcu)
        hw.write_text(mutate("ram_bytes", "65536"), encoding="utf8")
        d = run("assess", current)["data"]
        need(d["target_identity"]["status"] == "MATCH" and d["standard"]["configuration"] == "PASS",
             "smaller board RAM rejected")
        hw.write_text(mutate("package", '"LQFP100"'), encoding="utf8")
        d = run("assess", current)["data"]
        need(d["standard"]["configuration"] == "FAIL" and d["diagnostic"]["code"] == "SS203", "missing reason")
        legacy = re.sub(r"^(?:profile|header)_sha256 = .*\n", "", source, flags=re.M)
        hw.write_text(legacy, encoding="utf8")
        d = run("assess", current)["data"]
        need(d["target_identity"]["status"] == "UNKNOWN" and d["standard"]["configuration"] == "PASS",
             "legacy target promoted or lost")
        hw.write_text(source, encoding="utf8")
        print("PASS CLI pack agreement, part spelling, bounds, stale profile and legacy diagnostics")
    return results


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="ss-target-") as tmp:
        cases = exercise(Path(tmp), args.before)
    diff = [k for k, v in cases.items() if v["verdict"] == "FAIL"]
    print("target consistency", len(cases), "mismatches", diff)
    need(args.before or not diff, "mismatched cases")
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as out:
            json.dump(dict(schema=1, cli=sha(EXE), scope="host preview and validation only",
                           phase="inherited" if args.before else "fixed", cases=cases),
                      out, sort_keys=True, indent=2)
            out.write("\n")
