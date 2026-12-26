"""Rebuild the reviewed STM32 reset-only Protected port table from local inputs.

Use the same pack inputs as the HAL/LL regression for F4/H7 and the official
STMicroelectronics/cmsis-device-<family>/Include checkouts elsewhere. No
vendor source or scripts are executed, included in the SDK or uploaded.
"""
import argparse
from collections import Counter
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/stm32"))
import cmsis
import inventory
from inventory import require
import target

OUTPUT = ROOT / "tools/config/src/chip/reset/parts.rs"
# Clock bank, compare instance, IRQ. See docs/PROTECTED_PORTS.md for sources.
BANKS = {
    "F407": (0x40023840, 0x40023820, 0xe0042008),
    "G474": (0x40021058, 0x40021038, 0xe0042008),
    "H743": (0x580244e8, 0x58024490, 0x5c00103c),
    "F3": (0x4002101c, 0x40021010, 0xe0042008),
    "L1": (0x40023824, 0x40023818, 0xe0042008),
    "L4": (0x40021058, 0x40021038, 0xe0042008),
    "H7ab": (0x58024548, 0x58024490, 0x5c00103c),
    "H7rs": (0x58024548, 0x58024490, 0x5c00103c),
    "Wle": (0x58000058, 0x58000038, 0xe004203c),
    "Wb": (0x58000058, 0x58000038, 0xe004203c),
}
FAMILIES = {
    "F2": ("F407", 5, 50), "F3": ("F3", 2, 28), "F4": ("F407", 5, 50),
    "F7": ("F407", 5, 50), "G4": ("G474", 2, 28), "H7": ("H743", 5, 50),
    "L1": ("L1", 5, 46), "L4": ("L4", 2, 28), "L4+": ("L4", 2, 28),
    "WB": ("Wb", 2, 28), "WL": ("Wle", 2, 27),
}


def selection(r):
    mcu, family = r["part"], r["family"][5:]
    if family not in FAMILIES or len(r["cores"]) != 1:
        return None
    if mcu.startswith(("STM32H7A", "STM32H7B")):
        return "H7ab", 5, 50
    if mcu.startswith(("STM32H7R", "STM32H7S")):
        return "H7rs", 5, 54
    if mcu.startswith(("STM32G473", "STM32G474", "STM32G483", "STM32G484")):
        return "G474", 5, 50
    if family == "L1" and mcu[10] not in "CDE":
        return None  # no 32-bit TIM5 in low density categories
    if family == "F3" and mcu[5:9] in {"F301", "F318", "F328", "F334"}:
        return None
    if family == "F3" and mcu[5:9] in {"F302", "F303"} and mcu[10] in "468":
        return None  # no MPU
    return FAMILIES[family]


def includes(ref, series):
    family = series[5:-2]
    if family in ("f4", "h7"):
        variable = os.environ.get("STM32CUBE_" + family.upper())
        candidates = [Path(variable)] if variable else []
        if not variable:
            for root in (Path.home() / "STM32Cube/Repository", ref.parent.parent / "Embedded/STM32/Repository"):
                candidates.extend(sorted(root.glob("STM32Cube_FW_" + family.upper() + "_*"), reverse=True))
        for pack in candidates:
            path = target._device_include_dir(series, pack=pack)
            if path:
                return path
    return ref / ("cmsis-device-" + family) / "Include"


@lru_cache(maxsize=None)
def review(path, clock, instance, irq, cpu, fpu):
    h = cmsis.Header(path)
    target._check_header(h, {"cpu": cpu, "fpu": fpu})
    require(h.facts["mpu"] == 1 and h.macros.number("__NVIC_PRIO_BITS") == 4, f"{path.name}: MPU or priority")
    name = f"TIM{instance}"
    base, bit = (0x40000000, 0) if instance == 2 else (0x40000c00, 3)
    bank = BANKS[clock]
    require(h.irq.get(name) == irq and h.macros.number(name + "_BASE") == base, f"{path.name}: {name} IRQ/base")
    require(re.search(r"(?m)^\s*#define\s+IS_TIM_32B_COUNTER_INSTANCE\b[^\n]*?\b"+name+r"\b", h.text),
            f"{path.name}: {name} 32-bit declaration")
    for op, address in zip(("enable", "reset"), bank):
        actual = [(p["address"], p["bit"]) for p in h.rcc[name][op] if not p["register"].startswith("C2")]
        require(actual == [(address, bit)], f"{path.name}: {name} {op} {actual}")
    debug = h.macros.number("DBGMCU_BASE")
    require(any(debug + v["offset"] == bank[2] and "APB1" in reg for reg, v in h.types["DBGMCU"].items())
            and any(re.search(r"^DBGMCU_APB1\w*_TIM" + str(instance) + r"(_STOP)?_Msk$", k)
                    and h.macros.number(k) == 1 << bit for k in h.macros.expr), f"{path.name}: debug freeze")
    for key, offset in dict(CR1=0, DIER=12, SR=16, EGR=20, CCMR1=24, CCER=32, CNT=36, PSC=40, ARR=44, CCR1=52).items():
        field = h.types["TIM"][key]
        require((field["offset"], field["bits"]) == (offset, 32), f"{path.name}: TIM.{key}")
    for reg, mask in [("RCC_CFGR_SWS", 0x38 if clock.startswith("H7") else 12),
                      ("TIM_DIER_CC1IE", 2), ("TIM_SR_CC1IF", 2)]:
        require(h.macros.number(reg) == mask, f"{path.name}: {reg} mask")
    if clock in ("Wle", "L4", "Wb"):
        require(h.macros.number("RCC_CR_MSIRANGE") == 0xf0, f"{path.name}: MSI")
        if clock == "Wb":
            require(h.macros.number("PWR_BASE") + h.types["PWR"]["CR4"]["offset"] == 0x5800040c
                    and h.macros.number("PWR_CR4_C2BOOT") == 0x8000, f"{path.name}: CPU2 release")
        else:
            require(h.types["RCC"]["CSR"]["offset"] == 0x94 and h.macros.number("RCC_CSR_MSISRANGE") == 0xf00
                    and h.macros.number("RCC_CR_MSIRGSEL") == 8, f"{path.name}: MSI range mux")
    return h.facts["irq_count_lower_bound"], h.facts["sha256"]


def render(db, ref):
    catalog = inventory.products(db)
    version = inventory.database_version(db)
    require(version == "DB.6.0.150", "review the database revision first")
    variants = (ROOT / "tools/config/src/chip/variants.rs").read_text("utf8")
    native = {p[:12] + "x" + p[13:] for p in re.findall(r'mcu:"(STM32\w+)"', variants)}
    require(len(native) == 215 and native <= catalog.keys(), "review the native variant boundary")
    chips, orders, stats = {}, [], Counter()
    reviewed = set()
    for part, r in sorted(catalog.items()):
        if part in native or not r["Core"].startswith("Arm Cortex-M"):
            continue
        require(re.fullmatch(r"STM32(?:WBA[A-Z0-9]{5}x|[A-Z0-9]{7}x[A-Z0-9]?)", part), part)
        d = target.resolve(db, part, catalog=catalog)
        t = d["target"]
        # Keep baseline geometry independent of compare support. Never infer a
        # Protected port from the architecture or the name of a related MCU.
        sel = selection(r)
        define = t["cmsis_define"]
        require(re.fullmatch(r"STM32[A-Za-z0-9_]+", define), define)
        compare = "None"
        if sel and d["starter_ram_bytes"] >= 28*1024 and t["flash_max_bytes"] >= 64*1024:
            header = includes(ref, t["series"])
            resolved, path = target.device_header(t["series"], part, t["family"], header=header)
            require(define == resolved, f"{part}: {define} != {resolved}")
            irq_count, sha = review(path, *sel, t["cpu"], t.get("fpu"))
            require(t["irq_count"] >= irq_count > sel[2], f"{part}: IRQ range")
            compare = (f'Some(Compare {{ clock: Bank::{sel[0]}, timer: {sel[1]}, irq: {sel[2]}, '
                       f'cmsis_vectors: {irq_count}, hash: "{sha}" }})')
            stats[r["family"]] += 1
            reviewed.add(define)
        fp = 'Some(' + json.dumps(t["fpu"]) + ')' if "fpu" in t else "None"
        info = (f'Header {{ family: "{t["family"]}", series: "{t["series"]}", define: "{define}", '
                f'cpu: "{t["cpu"]}", fpu: {fp}, hz: {t["reset_clock_hz"]}, '
                f'flash: {t["flash_base"]:#x}, ram: {t["ram_base"]:#x}, vectors: {t["irq_count"]}, '
                f'multicore: {str(d["multicore"]).lower()}, compare: {compare} }}')
        # Different densities can share a device define but not an admission decision.
        key = (define, info)
        chips[key] = info
        require(re.fullmatch(r"[A-Za-z0-9.+_ -]+", r["package"]), r["package"])
        require(re.fullmatch(r"[0-9a-f]{64}", t["db_sha256"]), part)
        require(not (t["flash_max_bytes"] % 1024 or t["ram_max_bytes"] % 1024), part)
        orders.append((part, r["package"], key, t["flash_max_bytes"] // 1024,
                       t["ram_max_bytes"] // 1024, t["db_sha256"]))
    require(len(orders) + len(native) == 2442, "Cortex-M coverage changed")
    head = ["// @generated by scripts/stm32_compare.py. SSRTOS port bindings only, no vendor code.",
            "use super::{Bank, Compare, Header, Order};", f'pub(super) const VERSION: &str = "{version}";',
            "#[rustfmt::skip]", "pub(super) static HEADERS: &[Header] = &["]
    ids = {k: i for i, k in enumerate(sorted(chips))}
    head.extend("    " + chips[k] + "," for k in ids)
    head += ["];", "#[rustfmt::skip]", "pub(super) static ORDERS: &[Order] = &["]
    head += [f'    Order("{m}", "{p}", {ids[h]}, {f}, {r}, "{sha}"),' for m,p,h,f,r,sha in orders]
    print("Catalog", len(orders), "reviewed", len(reviewed), "CMSIS bindings,", sum(stats.values()), "Protected", dict(stats))
    return ("\n".join(head) + "\n];\n").encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--ref", type=Path, default=Path(os.environ.get(
        "STM32_REF_DIR", Path(os.environ.get("SS_TOOLS", Path.home())) / "STM32-Reference")))
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    raw = render(inventory.db_path(args.db), args.ref)
    if args.write:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    inventory.checked_output(OUTPUT, raw, args.write)


if __name__ == "__main__":
    main()
