"""Derive a deterministic, host-only SSRTOS target profile from local CubeMX data.

This module never executes vendor scripts, never guesses a Protected budget timer
or native peripheral MMIO map, and never embeds ST files in the SDK.
"""
from pathlib import Path
import re
import json

import cmsis
import inventory
from inventory import checked_file, database_version, digest, require, xml


# Family-level architectural defaults cross-checked against ST Reference Manuals
# and CubeMX RCC/NVIC definitions. A local CMSIS header (--header or --pack)
# refines and cross-checks cmsis_define, irq_count and FPU presence.
FAMILY_DEFAULTS = {
    "STM32C0":  dict(series="stm32c0xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=12_000_000, irq_count=32),
    "STM32F0":  dict(series="stm32f0xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=8_000_000,  irq_count=32),
    "STM32F1":  dict(series="stm32f1xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=8_000_000,  irq_count=68),
    "STM32F2":  dict(series="stm32f2xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=16_000_000, irq_count=81),
    "STM32F3":  dict(series="stm32f3xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=8_000_000,  irq_count=85),
    "STM32F4":  dict(series="stm32f4xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=16_000_000, irq_count=98),
    "STM32F7":  dict(series="stm32f7xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=16_000_000, irq_count=112),
    "STM32G0":  dict(series="stm32g0xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=16_000_000, irq_count=32),
    "STM32G4":  dict(series="stm32g4xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=16_000_000, irq_count=102),
    "STM32H5":  dict(series="stm32h5xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=64_000_000, irq_count=134),
    "STM32H7":  dict(series="stm32h7xx",  flash_base=0x0800_0000, ram_base=0x2400_0000, reset_hz=64_000_000, irq_count=164),
    "STM32L0":  dict(series="stm32l0xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=2_097_000,  irq_count=32),
    "STM32L1":  dict(series="stm32l1xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=2_097_000,  irq_count=58),
    "STM32L4":  dict(series="stm32l4xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=4_000_000,  irq_count=95),
    "STM32L4+": dict(series="stm32l4xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=4_000_000,  irq_count=95),
    "STM32L5":  dict(series="stm32l5xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=4_000_000,  irq_count=109),
    # STM32N6 has no internal Flash; FSBL/debugger loads code into internal AXISRAM1.
    "STM32N6":  dict(series="stm32n6xx",  flash_base=0x3400_0000, ram_base=0x3408_0000, reset_hz=64_000_000, irq_count=180, code_in_ram=True),
    "STM32U0":  dict(series="stm32u0xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=4_000_000,  irq_count=32),
    "STM32U3":  dict(series="stm32u3xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=12_000_000, irq_count=128),
    "STM32U5":  dict(series="stm32u5xx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=4_000_000,  irq_count=138),
    "STM32WB":  dict(series="stm32wbxx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=4_000_000,  irq_count=63),
    "STM32WB0": dict(series="stm32wb0x",  flash_base=0x1004_0000, ram_base=0x2000_0000, reset_hz=16_000_000, irq_count=32),
    "STM32WBA": dict(series="stm32wbaxx", flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=16_000_000, irq_count=72),
    "STM32WL":  dict(series="stm32wlxx",  flash_base=0x0800_0000, ram_base=0x2000_0000, reset_hz=4_000_000,  irq_count=62),
    "STM32WL3": dict(series="stm32wl3x",  flash_base=0x1004_0000, ram_base=0x2000_0000, reset_hz=16_000_000, irq_count=32),
}


def _cpu_profile(core_label, part, family):
    norm = (core_label or "").strip().lower()
    if "cortex-a" in norm:
        return None
    if "cortex-m0+" in norm or "cortex-m0plus" in norm:
        return dict(cpu="cortex-m0plus", target="thumbv6m-none-eabi", driver="v6m", fpu=None)
    if "cortex-m0" in norm:
        return dict(cpu="cortex-m0", target="thumbv6m-none-eabi", driver="v6m", fpu=None)
    if "cortex-m33" in norm:
        return dict(cpu="cortex-m33", target="thumbv8m.main-none-eabihf", driver="v8m", fpu="fpv5-sp-d16")
    if "cortex-m3" in norm:
        return dict(cpu="cortex-m3", target="thumbv7m-none-eabi", driver="v7m", fpu=None)
    if "cortex-m4" in norm:
        # ST STM32WLxx CMSIS primary (CM4) defines __FPU_PRESENT = 0.
        if family == "STM32WL":
            return dict(cpu="cortex-m4", target="thumbv7em-none-eabi", driver="v7em", fpu=None)
        return dict(cpu="cortex-m4", target="thumbv7em-none-eabihf", driver="v7em", fpu="fpv4-sp-d16")
    if "cortex-m7" in norm:
        # F72x/F73x/F74x/F75x implement single-precision FPv5; F76x/F77x and H7 implement DP FPv5.
        dp = family == "STM32H7" or part.startswith(("STM32F76", "STM32F77"))
        return dict(cpu="cortex-m7", target="thumbv7em-none-eabihf", driver="v7em",
                    fpu="fpv5-d16" if dp else "fpv5-sp-d16")
    if "cortex-m55" in norm:
        # Scalar Armv8.1-M profile matching arch/arm (no MVE vector context saved).
        return dict(cpu="cortex-m55", target="thumbv8m.main-none-eabihf", driver="v81m", fpu="fpv5-sp-d16")
    return None


def _contiguous_ram_bytes(family, part, total_ram_kib):
    """Conservative contiguous main SRAM bound so the linker never spans a memory hole."""
    total = total_ram_kib * 1024
    if family == "STM32N6":
        # AXISRAM1/2 split: 512 KiB code window at 0x3400_0000, 512 KiB data window at 0x3408_0000.
        return 512 * 1024, "STM32N6 splits internal AXISRAM into 512 KiB code + 512 KiB RAM windows by default"
    if family == "STM32H7":
        if part.startswith(("STM32H7R", "STM32H7S")):
            return min(total, 128 * 1024), "STM32H7R/S fixed AXI SRAM2 only, excludes configurable TCM windows"
        if part.startswith(("STM32H72", "STM32H73")):
            return min(total, 320 * 1024), ("STM32H72x/73x starts with 128 KiB fixed AXI SRAM. "
                                             "A larger window requires the board's TCM_AXI_SHARED option (RM0468 Table 8).")
        if part.startswith(("STM32H7A", "STM32H7B")):
            return min(total, 1024 * 1024), "STM32H7A/B AXI SRAM (0x2400_0000) contiguous bound"
        if part.startswith("STM32H742"):
            return min(total, 384 * 1024), "STM32H742 AXI SRAM (0x2400_0000) contiguous bound"
        return min(total, 512 * 1024), "STM32H7 AXI SRAM (0x2400_0000) excludes non-contiguous DTCM/D2/D3 banks"
    if family == "STM32F4":
        # F405/407/415/417/427/429/437/439/469/479 include 64 KiB CCM at 0x1000_0000 in CubeMX Ram total.
        if part.startswith(("STM32F405", "STM32F407", "STM32F415", "STM32F417",
                            "STM32F427", "STM32F429", "STM32F437", "STM32F439",
                            "STM32F469", "STM32F479")) and total > 64 * 1024:
            return total - 64 * 1024, "Excludes 64 KiB CCM (0x1000_0000) from contiguous SRAM1/2 at 0x2000_0000"
    if family == "STM32F3":
        # F303xB/C/D/E and F358/F398 include 8..16 KiB CCM at 0x1000_0000 in CubeMX Ram total.
        if part.startswith(("STM32F303", "STM32F328", "STM32F334", "STM32F358", "STM32F398")) and total >= 16 * 1024:
            ccm = 16 * 1024 if total >= 80 * 1024 else (8 * 1024 if total >= 40 * 1024 else 4 * 1024)
            return total - ccm, "Excludes CCM (0x1000_0000) from contiguous SRAM at 0x2000_0000"
    if family == "STM32G4":
        # G411/G414 do not share a common SRAM geometry. Ignore advertised
        # totals larger than the actual continuous non-CCM window.
        if part.startswith("STM32G414"):
            return min(total, 40 * 1024), "G414 SRAM1 only, excludes CCM"
        if part.startswith("STM32G411"):
            cap = 96 if part[10] == "C" else 22
            return min(total, cap * 1024), "G411 SRAM1/2 only, excludes CCM"
        if total >= 128 * 1024:
            return 96 * 1024, "Excludes CCM from contiguous SRAM1/2 at 0x2000_0000"
    if family == "STM32L4":
        # L47x/48x/49x/4Ax have SRAM1 at 0x2000_0000 and SRAM2 at 0x1000_0000 (aliased contiguously on L49x/L4Ax, separate on L47x/48x).
        if part.startswith(("STM32L47", "STM32L48")) and total >= 128 * 1024:
            return 96 * 1024, "Excludes separate 32 KiB SRAM2 (0x1000_0000) on STM32L47x/L48x"
    if family == "STM32WB":
        # AN5451 and AN5811. SRAM2a/b are at 0x20030000, possibly shared
        # with CPU2. Do not treat the total reported by CubeMX as SRAM1.
        cap = {"WB10": 12, "WB15": 12, "WB1M": 12, "WB30": 32, "WB35": 32,
               "WB50": 64, "WB55": 192 if total_ram_kib == 256 else 64, "WB5M": 192}
        require(part[5:9] in cap, "review SRAM1 for " + part)
        return min(total, cap[part[5:9]] * 1024), "WB CPU1 SRAM1 only, excludes wireless SRAM"
    if family == "STM32WL" and total_ram_kib == 20:
        return 16 * 1024, "WL small-density SRAM1 only, SRAM2 starts at 0x20008000"
    if family == "STM32U5":
        # RM0456 / AN5766. The total also counts SRAM4 and backup SRAM,
        # neither of which follows SRAM1/2/3[/5/6] at 0x2000_0000.
        limits = {"U53": 256, "U54": 256, "U57": 768, "U58": 768,
                  "U59": 2496, "U5A": 2496, "U5F": 3008, "U5G": 3008}
        require(part[5:8] in limits, "review contiguous SRAM for " + part)
        return min(total, limits[part[5:8]] * 1024), "Excludes low-power SRAM4 and backup SRAM"
    return total, None


def _default_cmsis_define(family, part):
    """Best-effort ST CMSIS device macro; refined from stm32*xx.h when --pack/--header is supplied."""
    p = part.upper()
    if family == "STM32WBA":
        return p[:10] + "xx"
    if family == "STM32F1":
        density = p[10:11] if len(p) > 10 else "B"
        if p.startswith("STM32F100") and density in ("4", "6"):
            return "STM32F100xB"
        if p.startswith(("STM32F105", "STM32F107")):
            return p[:9] + "xC"
        group = {"4": "6", "6": "6", "8": "B", "B": "B", "C": "E", "D": "E", "E": "E", "F": "G", "G": "G"}.get(density, "B")
        return p[:9] + "x" + group
    if family == "STM32F3" and p[5:9] in {"F301", "F302", "F303", "F334", "F373"}:
        group = "C" if p.startswith("STM32F373") else {"B": "C", "C": "C", "D": "E", "E": "E"}.get(p[10], "8")
        return p[:9] + "x" + group
    if family == "STM32G4" and p.startswith("STM32G411"):
        return p[:9] + ("xC" if p[10] == "C" else "xB")
    if family == "STM32F7" and p.startswith(("STM32F768", "STM32F778")):
        # ST's stm32f7xx.h explicitly lists F768AI and F778AI under 769/779.
        return p[:8] + "9xx"
    if family == "STM32F4":
        if p.startswith("STM32F401"):
            return "STM32F401xE" if p[10:11] in ("D", "E") else "STM32F401xC"
        if p.startswith("STM32F411"):
            return "STM32F411xE"
        if p.startswith(("STM32F410", "STM32F412")) and len(p) > 9:
            return p[:9] + p[9:10] + "x"
    if p.startswith(("STM32H745", "STM32H747")) and p[10:11] == "G":
        return p[:9] + "xG"
    if family == "STM32H7" and p.endswith("Q") and p[:9] in ("STM32H7A3", "STM32H7B3", "STM32H7B0", "STM32H730"):
        return p[:9] + "xxQ"
    if family == "STM32L0" and len(p) >= 9:
        return p[:9] + "xx"
    if family == "STM32L1":
        density = p[10:11] if len(p) > 10 else "B"
        group = {"6": "B", "8": "B", "B": "B", "C": "C", "D": "D", "E": "E"}.get(density, "B")
        if (group == "C" and p[9:10] in ("Q", "Z")) or (group in ("B", "C") and p.endswith("A")):
            group += "A"
        elif group == "D" and len(p) > 13 and p.endswith("X"):
            group += "X"
        return p[:9] + "x" + group
    if family in ("STM32WB0", "STM32WL3") and len(p) >= 9:
        return p[:9]
    return p[:9] + "xx"


def match_umbrella_define(device_dir, series, part):
    """Resolve the exact CMSIS device macro and header from a local stm32<series>.h."""
    umbrella = device_dir / (series + ".h")
    if not umbrella.is_file():
        return None, None
    txt = inventory.c_source(umbrella)
    pairs = re.findall(r'(?m)^\s*#\s*(?:if|elif)\s+defined\s*\(\s*(STM32[A-Za-z0-9_]+)\s*\)\s*#\s*include\s+["<](stm32[a-z0-9_]+\.h)[">]', txt)
    p = part.upper()
    if p[5:7] in ("F3", "L1", "F7", "G4") or p.startswith("STM32WBA"):
        expected = _default_cmsis_define("STM32WBA" if p.startswith("STM32WBA") else p[:7], part)
        exact = {(d, h) for d, h in pairs if d == expected}
        if len(exact) == 1:
            return next(iter(exact))
        return None, None
    # Exact 9-char prefix match, preferring density/package letter match then 'xx'.
    matches = []
    for define, header in pairs:
        if not define.upper().startswith(p[:9]):
            continue
        suffix = define[9:]
        if p.startswith("STM32F100") and p[10:11] in ("4", "6") and define == "STM32F100xB":
            score = 5
        elif p.endswith("Q") and define.endswith("Q"):
            score = 4
        elif not p.endswith("Q") and define.endswith("Q"):
            continue
        elif len(suffix) == 2 and suffix[0] == "x" and suffix[1] != "x":
            # Density-encoded define like STM32F103xB / STM32F401xC / STM32H747xG
            density = p[10:11] if len(p) > 10 else ""
            if density == suffix[1].upper():
                score = 5
            elif (density, suffix[1].upper()) in (("4", "6"), ("8", "B"), ("C", "E"), ("D", "E"), ("F", "G"), ("B", "C"), ("8", "C")):
                score = 3
            else:
                continue
        elif len(suffix) == 2 and suffix[1] == "x" and suffix[0] != "x":
            # Pin-count encoded define like STM32F410Rx / STM32F412Zx
            pin_code = p[9:10] if len(p) > 9 else ""
            if pin_code == suffix[0].upper():
                score = 5
            else:
                continue
        else:
            score = 2
        matches.append((score, define, header))
    if not matches:
        return None, None
    matches.sort(key=lambda row: (-row[0], row[1]))
    if len({(d, h) for score, d, h in matches if score == matches[0][0]}) != 1:
        return None, None
    return matches[0][1], matches[0][2]


def _device_include_dir(series, pack=None, header=None):
    if header:
        return header.parent if header.is_file() else header
    if pack:
        drivers = pack if pack.name == "Drivers" else pack / "Drivers"
        for name in (series.upper().replace("XX", "xx"), series):
            cand = drivers / "CMSIS/Device/ST" / name / "Include"
            if cand.is_dir():
                return cand
        st_dir = drivers / "CMSIS/Device/ST"
        if st_dir.is_dir():
            for child in st_dir.iterdir():
                if child.name.lower() == series and (child / "Include").is_dir():
                    return child / "Include"
    return None


def _profile_sha256(part, package, profile):
    """Match TargetProfile::identity in ss-config. Only generated fields are bound."""
    fields = [
        "source", "family", "series", "cmsis_define", "cpu", "fpu", "flash_base",
        "flash_max_bytes", "ram_base", "ram_max_bytes", "irq_count", "reset_clock_hz",
        "db_version", "db_sha256", "header_sha256",
    ]
    values = ["ssrtos-cubemx-profile-1", part, package, *(profile.get(k) for k in fields)]
    return digest(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode())


def device_series(family, part):
    if part.startswith(("STM32H7R", "STM32H7S")):
        return "stm32h7rsxx"
    return FAMILY_DEFAULTS[family]["series"]


def device_header(series, part, family, pack=None, header=None):
    """An explicit input must be usable for this device. A split header is allowed."""
    require(not (pack and header), "choose either a Cube pack or a CMSIS header")
    inc = _device_include_dir(series, pack=pack, header=header)
    require(inc and inc.is_dir(), f"missing CMSIS device include directory for {series}")
    define, leaf = match_umbrella_define(inc, series, part)
    if not define:
        require(not pack and not (inc / (series + ".h")).exists(),
                f"cannot select an unambiguous device macro for {part} from {series}.h")
        define = _default_cmsis_define(family, part)
        leaf = define.lower() + ".h"
    require(leaf and (inc / leaf).is_file(), "missing CMSIS device header for " + part)
    if header and header.is_file():
        require(header.name.lower() == leaf.lower(), "CMSIS header does not match the selected device")
    return define, inc / leaf


def read_header(path, part):
    """Use the same CPU view for inspection, target resolution and generator input."""
    primary = {"H745":"cm7","H747":"cm7","H755":"cm7","H757":"cm7",
               "WL54":"cm4","WL55":"cm4","WL5M":"cm4"}.get(part[5:9].upper())
    return cmsis.Header(path, primary=primary)


def _check_header(parsed, cpu_info):
    """Check architecture as well as the name. Do not silently change the ABI."""
    expected = "cm" + cpu_info["cpu"].removeprefix("cortex-m")
    cores = re.findall(r'(?m)^\s*#\s*include\s*[<"]core_(cm\w+)\.h[>"]', parsed.text)
    require(expected in cores, "CMSIS header does not match the selected core")
    fpu, count = parsed.facts["fpu"], parsed.facts["irq_count_lower_bound"]
    require(1 <= count <= (32 if expected in ("cm0", "cm0plus") else 240),
            "CMSIS IRQ table missing or outside supported range")
    if fpu == 0 and expected == "cm33":
        cpu_info = dict(cpu_info, fpu=None, target="thumbv8m.main-none-eabi")
    require(fpu == 1 if cpu_info["fpu"] else fpu in (0, None), "CMSIS FPU conflict")
    return cpu_info


def resolve(db, requested, pack=None, header=None, *, catalog=None):
    """Resolve any CubeMX STM32 part into a host target descriptor."""
    part_row = inventory.lookup(inventory.products(db) if catalog is None else catalog, requested)
    part = requested.strip().upper()
    if "X" in part and part_row["part"].upper() == part:
        part = part_row["part"]
    family = part_row.get("family") or ""
    cores = part_row.get("cores") or ([part_row["Core"]] if part_row.get("Core") else [])
    primary = cores[0] if cores else ""
    xml_path = db / (part_row["group"] + ".xml")
    xml_sha = digest(checked_file(xml_path)) if xml_path.is_file() else None
    mcu_root = xml(xml_path) if xml_path.is_file() else None
    if not family and mcu_root is not None:
        family = mcu_root.get("Family") or ""

    cpu_info = _cpu_profile(primary, part, family)
    if cpu_info is None:
        return dict(
            schema=1,
            part=part,
            family=family,
            package=part_row.get("package"),
            cores=cores,
            supported_mcu=False,
            tier="unsupported_mpu" if any("Cortex-A" in c for c in cores) else "unsupported",
            reason="Cortex-A MPU SoC is outside SSRTOS single-core Cortex-M MCU targets"
            if any("Cortex-A" in c for c in cores)
            else f"unsupported CPU core {primary or 'unknown'}",
            db_version=database_version(db),
            db_sha256=xml_sha,
        )

    defaults = FAMILY_DEFAULTS.get(family)
    require(defaults is not None, f"unmapped STM32 family {family} for {part}")
    require(xml_sha and mcu_root is not None, f"missing local CubeMX device XML for {part}")
    series = device_series(family, part)
    ram_base = defaults["ram_base"]
    if part.startswith(("STM32H7R", "STM32H7S")):
        # RM0477 memory map. SRAM1/3 are configurable ITCM/DTCM windows.
        ram_base = 0x2402_0000
    flash_kib = int(part_row["Flash"]) if part_row.get("Flash") and str(part_row["Flash"]).isdigit() else 0
    ram_kib = int(part_row["Ram"]) if part_row.get("Ram") and str(part_row["Ram"]).isdigit() else 0
    require(ram_kib > 0, f"missing RAM size in CubeMX database for {part}")

    warnings = []
    if family in ("STM32L0", "STM32L1"):
        warnings.append("The 1 kHz starter uses a nominal 2097000 Hz model for MSI "
                        "(CMSIS 2097152 Hz, 2097 cycles/tick). Review rate tolerance before use.")
    if family == "STM32N6":
        warnings.append("Assumes a 64 MHz CPU at loader handoff. Verify Boot ROM and FSBL clock setup "
                        "before use (UM3234). SSRTOS does not set up the PLL or change fuses.")
    if len(cores) > 1:
        warnings.append(
            f"Dual-core STM32 ({' + '.join(cores)}): SSRTOS uses only {primary}. The other core must remain stopped from reset"
        )
    code_in_ram = bool(defaults.get("code_in_ram"))
    if code_in_ram or flash_kib == 0:
        require(code_in_ram, f"zero internal flash on non-RAM-boot STM32 part {part}")
        flash_max_bytes = 512 * 1024
        warnings.append(
            "STM32N6 has no internal flash; code links into internal AXISRAM (0x34000000) for FSBL or debugger load"
        )
    else:
        flash_max_bytes = flash_kib * 1024

    ram_max_bytes, ram_note = _contiguous_ram_bytes(family, part, ram_kib)
    if ram_note:
        warnings.append(ram_note)
    if ram_max_bytes < 8 * 1024:
        warnings.append(
            f"Small SRAM ({ram_max_bytes} B): default 4 KiB exception stack may leave insufficient room for threads"
        )

    cmsis_define = _default_cmsis_define(family, part)
    # Keep every implemented vector even when no device driver is enabled.
    irq_count = defaults["irq_count"]
    if part.startswith(("STM32F413", "STM32F423")):
        irq_count = 102
    if part.startswith(("STM32U599", "STM32U5A9")):
        irq_count = 139
    if part.startswith(("STM32U5F", "STM32U5G")):
        irq_count = 141
    if part.startswith("STM32WBA6"):
        irq_count = 82
    source = "cubemx"
    header_info = None

    if pack or header:
        cmsis_define, hdr_path = device_header(series, part, family, pack, header)
        parsed_hdr = read_header(hdr_path,part)
        cpu_info = _check_header(parsed_hdr, cpu_info)
        header_info = parsed_hdr.facts
        irq_count = max(16, header_info["irq_count_lower_bound"])
        source = "cubemx+cmsis"
    else:
        warnings.append("No CMSIS device header supplied. Confirm reset clock, vector count, FPU and linker regions before hardware use.")

    target = dict(
        source=source,
        family=family,
        series=series,
        cmsis_define=cmsis_define,
        cpu=cpu_info["cpu"],
        flash_base=defaults["flash_base"],
        flash_max_bytes=flash_max_bytes,
        ram_base=ram_base,
        ram_max_bytes=ram_max_bytes,
        irq_count=irq_count,
        reset_clock_hz=defaults["reset_hz"],
        db_version=database_version(db),
        db_sha256=xml_sha,
    )
    if cpu_info["fpu"]:
        target["fpu"] = cpu_info["fpu"]
    if header_info:
        target["header_sha256"] = header_info["sha256"]
    target["profile_sha256"] = _profile_sha256(part, part_row["package"], target)
    reason = None
    if ram_max_bytes < 4096 or flash_max_bytes < 4096:
        reason = "SS203 recognized device below the 4096 byte minimum for RAM or code space"

    return dict(
        schema=1,
        part=part,
        rpn=part_row.get("rpn"),
        family=family,
        package=part_row.get("package"),
        cores=cores,
        primary_core=primary,
        multicore=len(cores) > 1,
        code_in_ram=code_in_ram,
        starter_ram_bytes=min(ram_max_bytes, 128*1024) if part.startswith(("STM32H72", "STM32H73")) else ram_max_bytes,
        supported_mcu=True,
        reason=reason,
        tier="cubemx_standard",
        rust_target=cpu_info["target"],
        driver=cpu_info["driver"],
        target=target,
        cmsis_header=header_info,
        warnings=warnings,
    )
