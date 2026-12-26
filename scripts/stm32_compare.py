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
    "H503": (0x44020c9c, 0x44020c74, 0x44024008),
    "H5": (0x44020c9c, 0x44020c74, 0x44024008),
    "L5": (0x40021058, 0x40021038, 0xe0044008),
    "U5": (0x46020c9c, 0x46020c74, 0xe0044008),
    "U3": (0x40030c9c, 0x40030c74, 0xe0044008),
    "Wba": (0x46020c9c, 0x46020c74, 0xe0044008),
    "Wba50": (0x46020c9c, 0x46020c74, 0xe0044008),
    "C0": (0x4002103c, 0x4002102c, 0x40015808),
    "G0": (0x4002103c, 0x4002102c, 0x40015808),
    "U0": (0x40021058, 0x40021038, 0x40015808),
    "H7primary": (0x580244e8, 0x58024490, 0x5c00103c),
    "Wlprimary": (0x58000058, 0x58000038, 0xe004203c),
}
FAMILIES = {
    "C0": ("C0", 2, 15), "G0": ("G0", 2, 15), "U0": ("U0", 2, 15),
    "F2": ("F407", 5, 50), "F3": ("F3", 2, 28), "F4": ("F407", 5, 50),
    "F7": ("F407", 5, 50), "G4": ("G474", 2, 28), "H7": ("H743", 5, 50),
    "L1": ("L1", 5, 46), "L4": ("L4", 2, 28), "L4+": ("L4", 2, 28),
    "WB": ("Wb", 2, 28), "WL": ("Wle", 2, 27),
    "H5": ("H5", 2, 45), "U3": ("U3", 2, 45), "U5": ("U5", 2, 45),
    "L5": ("L5", 2, 45), "WBA": ("Wba", 2, 41),
}


def selection(r):
    mcu, family = r["part"], r["family"][5:]
    if family=="H7" and mcu[5:9] in ("H745","H747","H755","H757"):
        require(r["cores"] == ["Arm Cortex-M7", "Arm Cortex-M4"], mcu+": wrong CPU order")
        return "H7primary", 5, 50
    if family=="WL" and mcu[5:9] in ("WL54","WL55","WL5M"):
        require(r["cores"] == ["Arm Cortex-M4", "Arm Cortex-M0+"], mcu+": wrong CPU order")
        return "Wlprimary", 2, 27
    if family not in FAMILIES or len(r["cores"]) != 1:
        return None
    if family in {"C0", "G0", "U0"} and mcu[5:9] not in {
        "C071","C091","C092","G071","G081","G0B1","G0C1","U073","U083"
    }:
        return None
    if mcu.startswith("STM32H503"):
        return "H503", 2, 45
    if mcu.startswith("STM32WBA50"):
        return "Wba50", 2, 41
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
    if family in ("c0", "f4", "h7"):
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


def review_m33(h, clock, bank):
    """Check the single-domain STM32 alias only. No TrustZone transition or provisioning."""
    label = h.path.name
    rcc = h.types.get("RCC")
    if not rcc and clock == "Wba":
        # WBA54/55/5M have a conditional silicon-cut suffix after PRIVCFGR.
        # Parse only the common unconditional prefix up to that directive.
        [body] = re.findall(r"typedef\s+struct\s*\{([^{}]+)\}\s*RCC_TypeDef\s*;", h.text)
        prefix, sep, rest = body.partition("#")
        require(sep and "STM32WBAXX_SI_CUT1_0" in rest and "PRIVCFGR" in prefix,
                label + ": review WBA RCC branch")
        rcc = cmsis.structs("typedef struct {" + prefix + "} RCC_TypeDef;")["RCC"]
    base = h.macros.number("RCC_BASE_NS")
    h5 = clock in ("H5", "H503")
    enable, reset = ("APB1LENR", "APB1LRSTR") if h5 else ("APB1ENR1", "APB1RSTR1")
    for field, suffix, address in [(enable, "EN", bank[0]), (reset, "RST", bank[1])]:
        require(base + rcc[field]["offset"] == address and rcc[field]["bits"] == 32 and
                h.macros.number(f"RCC_{field}_TIM2{suffix}_Msk") == 1, label + ": TIM2 gate")
    if clock != "L5":
        for k, n in (("CR", 0), ("CFGR1", 0x1c), ("CFGR2", 0x20)):
            require(rcc[k]["offset"] == n, label + ": RCC." + k)
        require(h.macros.number("RCC_CFGR2_HPRE") == (7 if clock.startswith("Wba") else 15) and
                h.macros.number("RCC_CFGR2_PPRE1") == 0x70, label + ": divider")
    else:
        require(rcc["CR"]["offset"] == 0 and rcc["CFGR"]["offset"] == 8 and rcc["CSR"]["offset"] == 0x94,
                label + ": L5 RCC")
    if clock in ("U5", "U3"):
        require(rcc["ICSCR1"]["offset"] == 8 and rcc["CSR"]["offset"] == (0xf4 if clock=="U5" else 0x114),
                label + ": MSI selection")
    masks = {
        "U3": {"CR_MSISON":1, "CR_MSISRDY":4, "ICSCR1_MSIRGSEL":0x800000, "CSR_MSISDIVS":0x3000},
        "U5": {"CR_MSISON":1, "CR_MSISRDY":4, "ICSCR1_MSIRGSEL":0x800000, "CSR_MSISSRANGE":0xf000},
        "L5": {"CR_MSION":1, "CR_MSIRDY":2, "CR_MSIRGSEL":8, "CSR_MSISRANGE":0xf00,
               "CFGR_HPRE":0xf0, "CFGR_PPRE1":0x700},
        "H5": {"CR_HSION":1, "CR_HSIRDY":2, "CR_HSIDIV":0x18},
        "Wba": {"CR_HSION":0x100, "CR_HSIRDY":0x400},
    }
    for name, mask in masks["H5" if h5 else "Wba" if clock.startswith("Wba") else clock].items():
        require(h.macros.number("RCC_"+name)==mask, label + ": " + name)
    tz = h.macros.number("FLASH_OPTSR2_TZEN_Msk" if h5 else "FLASH_OPTR_TZEN_Msk")
    if clock in ("H503","Wba50"):
        require(tz is None, label + ": unexpected TZEN")
    else:
        reg, offset, mask = ("OPTSR2_CUR", 0x70, 0xff000000) if h5 else ("OPTR", 0x40, 0x80000000)
        require(h.macros.number("FLASH_R_BASE_NS") == 0x40022000 and
                h.types["FLASH"][reg]["offset"] == offset and tz == mask, label + ": TZEN")
    require(h.macros.number("FLASH_BASE_NS")==0x08000000 and h.macros.number("SRAM1_BASE_NS")==0x20000000,
            label + ": memory aliases")


def check_primary(h, clock):
    if clock == "H7primary":
        regs = [("FLASH_R_BASE","FLASH","OPTSR_CUR",0x5200201c),
                ("RCC_BASE","RCC","GCR",0x580244a0)]
        masks = {"FLASH_OPTSR_BCM4":0x400000, "FLASH_OPTSR_BCM7":0x800000,
                 "RCC_GCR_BOOT_C2":8}
    else:
        regs = [("FLASH_REG_BASE","FLASH","OPTR",0x58004020),
                ("PWR_BASE","PWR","CR4",0x5800040c),
                ("PWR_BASE","PWR","SR2",0x58000414)]
        masks = {"FLASH_OPTR_ESE":0x100,"PWR_CR4_C2BOOT":0x8000,"PWR_SR2_C2BOOTS":1}
    for base,block,field,addr in regs:
        reg = h.types[block][field]
        require(reg["bits"]==32 and h.macros.number(base)+reg["offset"]==addr,
                f"{clock}: {block}.{field} address")
    require(all(h.macros.number(n)==v for n,v in masks.items()), f"{clock}: CPU2 boot conditions")


@lru_cache(maxsize=None)
def review(path, clock, instance, irq, cpu, fpu):
    primary = {"H7primary":"cm7","Wlprimary":"cm4"}.get(clock)
    h = cmsis.Header(path, primary=primary)
    if primary:
        check_primary(h, clock)
    target._check_header(h, {"cpu": cpu, "fpu": fpu})
    require(h.facts["mpu"] == 1 and h.macros.number("__NVIC_PRIO_BITS") == (2 if cpu=="cortex-m0plus" else 3 if clock=="L5" else 4), f"{path.name}: MPU or priority")
    name = f"TIM{instance}"
    base, bit = (0x40000000, 0) if instance == 2 else (0x40000c00, 3)
    bank = BANKS[clock]
    ns = cpu == "cortex-m33"
    suffix = "_NS" if ns else ""
    require(h.irq.get(name) == irq and h.macros.number(name + "_BASE"+suffix) == base, f"{path.name}: {name} IRQ/base")
    require(re.search(r"(?m)^\s*#define\s+IS_TIM_32B_COUNTER_INSTANCE\b[^\n]*?\b"+name+suffix+r"\b", h.text),
            f"{path.name}: {name} 32-bit declaration")
    if ns:
        review_m33(h, clock, bank)
    else:
        for op, address in zip(("enable", "reset"), bank):
            actual = [(p["address"], p["bit"]) for p in h.rcc[name][op] if not p["register"].startswith("C2")]
            require(actual == [(address, bit)], f"{path.name}: {name} {op} {actual}")
    if cpu == "cortex-m0plus":
        dev = "DBGMCU" if clock=="U0" else "DBG"
        mask = "DBGMCU_APBFZ1_DBG_TIM2_STOP" if clock=="U0" else "DBG_APB_FZ1_DBG_TIM2_STOP"
        require(h.macros.number(dev+"_BASE") + h.types[dev]["APBFZ1"]["offset"] == bank[2]
                and h.macros.number(mask) == 1, f"{path.name}: TIM2 debug freeze")
        gates = {"RCC_CFGR_SW":7, "RCC_CFGR_HPRE":0xf00, "RCC_CFGR_PPRE":0x7000}
        if clock=="U0":
            gates.update(RCC_CR_MSION=1, RCC_CR_MSIRDY=2, RCC_CR_MSIRGSEL=8, RCC_CR_MSIRANGE=0xf0,
                         RCC_CSR_MSISTBYRG=0xf00)
            require(h.types["RCC"]["CSR"]["offset"]==0x94, f"{path.name}: MSI reset range")
        else:
            gates.update(RCC_CR_HSION=0x100,RCC_CR_HSIRDY=0x400,RCC_CR_HSIDIV=0x3800)
        require(h.macros.number("RCC_BASE")==0x40021000 and h.types["RCC"]["CFGR"]["offset"]==8
                and all(h.macros.number(k)==v for k,v in gates.items()), f"{path.name}: reset clock")
    else:
        debug = h.macros.number("DBGMCU_BASE")
        require(any(debug + v["offset"] == bank[2] and "APB1" in reg for reg, v in h.types["DBGMCU"].items())
                and any(re.search(r"^DBGMCU_APB1\w*_TIM" + str(instance) + r"(_STOP)?_Msk$", k)
                        and h.macros.number(k) == 1 << bit for k in h.macros.expr), f"{path.name}: debug freeze")
    for key, offset in dict(CR1=0, DIER=12, SR=16, EGR=20, CCMR1=24, CCER=32, CNT=36, PSC=40, ARR=44, CCR1=52).items():
        field = h.types["TIM"][key]
        require((field["offset"], field["bits"]) == (offset, 32), f"{path.name}: TIM.{key}")
    sws = "RCC_CFGR1_SWS" if ns and clock!="L5" else "RCC_CFGR_SWS"
    for reg, mask in [(sws, 0x38 if clock.startswith("H7") or cpu=="cortex-m0plus" else 0x18 if clock.startswith("H5") else 12),
                      ("TIM_DIER_CC1IE", 2), ("TIM_SR_CC1IF", 2)]:
        require(h.macros.number(reg) == mask, f"{path.name}: {reg} mask")
    if clock in ("Wle", "Wlprimary", "L4", "Wb"):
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
        # Only these reviewed parts can opt into the compact reset layout.
        # Keep the 16 KiB handler stack and at least 4 KiB of kernel data.
        minimum_kib = {"C071":24, "F373":24, "G411":22}.get(part[5:9],28)
        if sel and d["starter_ram_bytes"] >= minimum_kib*1024 and t["flash_max_bytes"] >= 64*1024:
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
