"""Project-local, immutable snapshots of selected Cube drivers.

Reads local files and never executes a vendor script. Output keeps upstream
terms. The SSRTOS SDK does not contain this vendor code.
"""
from pathlib import Path
import json
import re
import tempfile
import inventory
import target as target_model
from inventory import checked_file, require, digest, encode


# Non-system STM32 peripheral stems allowed for flat Standard HAL/LL extensions.
# System-owned blocks (RCC, CORTEX, DMA/MDMA/BDMA/GPDMA, EXTI, NVIC, FLASH, PWR,
# GTZC, ICACHE/DCACHE) remain strictly excluded.
ALLOWED_STEMS = (
    "GPIO|USART|UART|LPUART|SPI|I2C|CAN|FDCAN|ADC|DAC|TIM|LPTIM|"
    "COMP|OPAMP|HRTIM|RNG|CRC|CRYP|HASH|I2S|SAI|ETH|DCMI|LTDC|DMA2D|"
    "QUADSPI|QSPI|OCTOSPI|OSPI|XSPI|FMC|FSMC|SDIO|SDMMC|RTC|IWDG|WWDG|"
    "CORDIC|FMAC|USB|PCD|HCD"
)

HAL_MODULE_MAP = {
    "usart": "uart",
    "lpuart": "uart",
    "quadspi": "qspi",
    "octospi": "ospi",
    "sdio": "sd",
    "sdmmc": "sd",
    "usb": "pcd",
    "fmc": "nor",
    "fsmc": "nor",
}

LL_MODULE_MAP = {
    "i2s": "spi",
    "uart": "usart",
    "quadspi": "qspi",
    "octospi": "ospi",
}

SERIES_CORE_DEFAULT = {
    "stm32c0xx": "cm0plus",
    "stm32f0xx": "cm0",
    "stm32f1xx": "cm3",
    "stm32f2xx": "cm3",
    "stm32f3xx": "cm4",
    "stm32f4xx": "cm4",
    "stm32f7xx": "cm7",
    "stm32g0xx": "cm0plus",
    "stm32g4xx": "cm4",
    "stm32h5xx": "cm33",
    "stm32h7xx": "cm7",
    "stm32h7rsxx": "cm7",
    "stm32l0xx": "cm0plus",
    "stm32l1xx": "cm3",
    "stm32l4xx": "cm4",
    "stm32l5xx": "cm33",
    "stm32n6xx": "cm55",
    "stm32u0xx": "cm0plus",
    "stm32u3xx": "cm33",
    "stm32u5xx": "cm33",
    "stm32wbxx": "cm4",
    "stm32wb0x": "cm0plus",
    "stm32wbaxx": "cm33",
    "stm32wlxx": "cm4",
    "stm32wl3x": "cm0plus",
}

CPU_TO_CMSIS_CORE = {
    "cortex-m0": "cm0",
    "cortex-m0plus": "cm0plus",
    "cortex-m3": "cm3",
    "cortex-m4": "cm4",
    "cortex-m7": "cm7",
    "cortex-m33": "cm33",
    "cortex-m55": "cm55",
}


def _find_subdir_ci(parent, expected):
    direct = parent / expected
    if direct.is_dir():
        return direct
    if parent.is_dir():
        target = expected.lower()
        for child in parent.iterdir():
            if child.is_dir() and child.name.lower() == target:
                return child
    return direct


def roots(series, pack, hal, header, core):
    if pack:
        require(not any((hal, header, core)), "use one pack or three explicit include paths")
        drivers = pack if pack.name == "Drivers" else pack / "Drivers"
        hal_root = _find_subdir_ci(drivers, series + "_HAL_Driver")
        hal = hal_root / "Inc"
        st_dev = _find_subdir_ci(drivers / "CMSIS/Device/ST", series)
        header = st_dev / "Include"
        core = drivers / "CMSIS/Include"
        if not core.is_dir():
            core = drivers / "CMSIS/Core/Include"
    require(all((hal, header, core)), "select --pack or --hal, --header and --core")
    if (hal / "Inc").is_dir():
        hal = hal / "Inc"
    if header.is_file():
        header = header.parent
    for p in [hal, header, core]:
        require(p.is_dir() and not p.is_symlink(), "missing local include directory")
    return hal.resolve(), header.resolve(), core.resolve()


def _series_matches_part(series, part):
    p = part.lower()
    if series in ("stm32wb0x", "stm32wl3x", "stm32wbaxx"):
        return p.startswith(series.rstrip("x"))
    return p.startswith(series[:7])


def _check_instances(raw, targets):
    """Check the selected CMSIS device's declarations, without running a preprocessor.
    A macro cannot establish pin availability or the active #if branch.
    """
    source = re.sub(rb"/\*.*?\*/|//[^\r\n]*", b"", raw, flags=re.S)
    names = {m.decode() for m in re.findall(rb"(?m)^\s*#\s*define\s+([A-Za-z][A-Za-z0-9_]*)\s+", source)}
    aliases = {"I2S": "SPI", "QSPI": "QUADSPI", "OSPI": "OCTOSPI"}
    used = set()
    for requested in targets:
        physical = requested
        for alias, controller in aliases.items():
            if physical.startswith(alias):
                physical = controller + physical[len(alias):]
                break
        # Some lines spell a single controller DAC or CAN rather than DAC1/CAN1.
        if physical in ("DAC1", "CAN1", "QUADSPI1") and physical not in names and physical[:-1] in names:
            physical = physical[:-1]
        if physical in ("DAC", "CAN", "QUADSPI") and (physical + "1") in names:
            physical += "1"
        if physical in ("FMC", "FSMC"):
            present = any(name.upper().startswith(physical + "_BANK")
                          or name == physical+"_R_BASE" for name in names)
        else:
            present = physical in names or physical + "_BASE" in names
        require(present, "SS223 controller not declared by the selected CMSIS device: " + requested)
        require(physical not in used, "SS223 duplicate physical controller " + physical)
        used.add(physical)


def snapshot(options):
    require(options.mcu and options.select, "missing MCU or instance map")
    spec = json.loads(options.select)
    part = options.mcu.strip().upper()
    cpu = spec["define"]
    name = spec["family"]
    require(
        re.fullmatch(r"STM32[A-Z0-9]{5,20}", part)
        and not part.startswith("STM32MP")
        and name in SERIES_CORE_DEFAULT
        and re.fullmatch(r"STM32[A-Za-z0-9_]{4,24}", cpu)
        and _series_matches_part(name, part)
        and _series_matches_part(name, cpu),
        "pack identity mismatch",
    )
    hal, device, core = roots(name, options.pack, options.hal, options.header, options.core)
    targets = spec["selection"]
    require(isinstance(targets, dict) and 1 <= len(targets) <= 32, "empty vendor device set")
    sources = set()
    hal_modules = set()
    ll_modules = set()
    managed = set(spec.get("managed", []))
    for physical, kind in targets.items():
        match = re.fullmatch(rf"({ALLOWED_STEMS})(?:\d{{1,2}}|[A-K])?", physical)
        require(match and kind in ("LL", "HAL"), "unsupported vendor API or device")
        stem = match[1].lower()
        if kind == "HAL":
            module = HAL_MODULE_MAP.get(stem, stem)
            hal_modules.add(module)
            # Macro paths avoid blocking UART calls, H7's premature EOT close
            # and the C0 HAL's unused DMA branch in polling-only I2C builds.
            macros = (
                module == "uart"
                or (name == "stm32h7xx" and module == "spi")
                or (name == "stm32c0xx" and module == "i2c")
            )
            if physical not in managed or not macros:
                src_name = name + "_hal_" + module + ".c"
                if (hal.parent / "Src" / src_name).is_file():
                    sources.add(src_name)
                else:
                    require(False, "missing HAL source " + src_name)
        else:
            ll_modules.add(LL_MODULE_MAP.get(stem, stem))
    files = {}
    notices = {}

    def add(group, base, leaf):
        key = group + "/" + leaf
        origin = base / leaf
        require(
            origin.resolve().is_relative_to(base)
            and re.fullmatch("[a-zA-Z0-9_./-]+", key)
            and ".." not in key
            and not any(k.lower() == key.lower() for k in files),
            "invalid/duplicate vendor input " + key,
        )
        files[key] = checked_file(origin)

    # A Tier B selection must match the same device chosen during target creation.
    dev_header = cpu.lower() + ".h"
    if spec.get("cubemx_standard") or not (device / dev_header).is_file():
        matched_def, matched_hdr = target_model.match_umbrella_define(device, name, part)
        require(matched_hdr is not None and matched_def == cpu,
                "CMSIS macro mismatch for " + part + ". Recreate the profile with --pack and review hardware.toml")
        dev_header = matched_hdr
    if options.header and options.header.is_file():
        require(options.header.name.lower() == dev_header.lower(), "CMSIS header does not match this device")
    for leaf in [dev_header, name + ".h", "system_" + name + ".h"]:
        add("Device", device, leaf)

    if spec.get("cubemx_standard"):
        selected_header = files["Device/" + dev_header]
        if spec.get("header_sha256"):
            require(digest(selected_header) == spec["header_sha256"],
                    "CMSIS header differs from the generated profile. Review the new pack before reuse")
        _check_instances(selected_header, targets)

    core_name = CPU_TO_CMSIS_CORE.get(spec.get("cpu") or "") or SERIES_CORE_DEFAULT[name]
    for file in sorted(core.glob("*.h")):
        if file.stem == "core_" + core_name or file.stem.startswith(
            ("cmsis_", "mpu_armv7", "mpu_armv8", "cachel1_armv7", "pac_armv81", "tz_context")
        ):
            add("Core", core, file.name)
    require("Core/core_" + core_name + ".h" in files, "CMSIS core header missing")
    if hal_modules:
        # Type declarations for DMA handles do not enable the DMA driver or register any IRQ.
        base_headers = [m for m in ("rcc", "gpio", "dma") if (hal / f"{name}_hal_{m}.h").is_file()]
        headers = base_headers + sorted(hal_modules - set(base_headers))
        guard = "__" + name.upper() + "_HAL_CONF_H"
        config = [
            "/* SSRTOS local build settings. No vendor startup or timebase. */",
            "#ifndef " + guard,
            "#define " + guard,
            "#define HAL_MODULE_ENABLED",
            "#define USE_RTOS 0U",
            "#define assert_param(expr) ((void)0U)",
        ]
        config += ["#define HAL_" + m.upper() + "_MODULE_ENABLED" for m in sorted(hal_modules)]
        config += ['#include "' + name + "_hal_" + m + '.h"' for m in headers]
        config += ["#endif", ""]
        files["Config/" + name + "_hal_conf.h"] = "\n".join(config).encode()
    for leaf in sorted(sources):
        add("Sources", hal.parent / "Src", leaf)
    # Keep headers transitively named by the modules (also inactive #if
    # branches). Do not crawl the vendor project or run a preprocessor.
    wanted = {name + "_ll_" + m + ".h" for m in ll_modules}
    if ll_modules and (hal / (name + "_ll_bus.h")).is_file():
        # Header-only inline bus clock gate macros (no RCC clock-tree source compiled).
        wanted.add(name + "_ll_bus.h")
    if hal_modules:
        wanted.add(name + "_hal.h")
    selected = set()

    def collect(data):
        for inc in re.findall(rb'(?m)^\s*#\s*include\s*["<]([A-Za-z0-9_/.-]+\.h)[">]', data):
            s = inc.decode("ascii")
            if (s.startswith(name + "_") or s.startswith("Legacy/")) and "_hal_conf." not in s and (hal / s).is_file():
                wanted.add(s)

    for data in files.values():
        collect(data)
    while wanted:
        leaf = wanted.pop()
        if leaf in selected:
            continue
        selected.add(leaf)
        add("HAL", hal, leaf)
        collect(files["HAL/" + leaf])
    for key, base in [("HAL", hal), ("Device", device), ("Core", core)]:
        notices[key] = {"terms": "NOASSERTION", "redistribute": False}
        for p in [base, base.parent, base.parent.parent]:
            notice = inventory.license_info(p)
            if "notice" in notice:
                add("Notices/" + key, p, notice["notice"])
                notices[key] = notice
                break
    manifest = dict(
        schema=1,
        part=part,
        define=cpu,
        selection=targets,
        managed=sorted(managed),
        sources=sorted(sources),
        use="project-local inputs. Review all upstream terms before redistribution",
        licenses=notices,
        files={k: digest(v) for k, v in files.items()},
    )
    encoded = encode(manifest)
    revision = digest(encoded)
    files["manifest.json"] = encoded
    prefix = "drivers/stm32/" + revision[:16]
    includes = [prefix + "/" + k for k in ("Config", "HAL", "Device", "Core") if any(x.startswith(k + "/") for x in files)]
    result = dict(
        prefix=prefix,
        includes=includes,
        sha256=revision,
        file_count=len(files),
        licenses=notices,
        sources=[prefix + "/Sources/" + s for s in sorted(sources)],
        written=False,
    )
    if options.out:
        require(options.generation == revision, "local driver inputs changed since preview")
        root = options.out.resolve(strict=True)
        require(root.is_dir() and (root / "hardware.toml").is_file(), "choose an SSRTOS project")
        dest = root / prefix
        require(dest.resolve() == dest, "refusing redirected vendor tree")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            require(
                all(checked_file(dest / k) == v for k, v in files.items())
                and {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()} == files.keys(),
                "local vendor snapshot modified, keep changes and choose a new revision",
            )
        else:
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                stage = Path(tmp) / "payload"
                for k, v in files.items():
                    target = stage / k
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as f:
                        f.write(v)
                require(not dest.exists(), "vendor destination changed during install")
                stage.rename(dest)
            result["written"] = True
    return result
