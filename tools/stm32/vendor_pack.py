"""Project-local, immutable snapshots of selected Cube drivers.

Reads local files and never executes a vendor script. Output keeps upstream
terms. The SSRTOS SDK does not contain this vendor code.
"""
from pathlib import Path
import json
import os
import re
import tempfile
import inventory
from inventory import checked_file, require, digest, encode


def roots(part,pack,hal,header,core):
    series=part[:7]+"xx"
    if pack:
        require(not any((hal,header,core)),"use one pack or three explicit include paths")
        drivers=pack if pack.name=="Drivers" else pack/"Drivers"
        hal=drivers/(series+"_HAL_Driver")/"Inc"
        header=drivers/"CMSIS/Device/ST"/series/"Include"
        core=drivers/"CMSIS/Include"
        if not core.is_dir():
            core=drivers/"CMSIS/Core/Include"
    require(all((hal,header,core)),"select --pack or --hal, --header and --core")
    if (hal/"Inc").is_dir():
        hal=hal/"Inc"
    if header.is_file():
        header=header.parent
    for p in [hal,header,core]:
        require(p.is_dir() and not p.is_symlink(),"missing local include directory")
    return hal.resolve(),header.resolve(),core.resolve()


def snapshot(options):
    require(options.mcu and options.select,"missing MCU or instance map")
    spec=json.loads(options.select)
    part=options.mcu
    cpu=spec["define"]
    name=spec["family"]
    require(re.fullmatch("STM32[A-Z0-9]{6}[TUP]6",part) and re.fullmatch("stm32[cfgh][0-9]xx",name)
            and re.fullmatch("STM32[A-Z0-9]{4}x[xBCE]",cpu) and cpu[:9]==part[:9]
            and name[:7]==part[:7].lower(),"pack identity mismatch")
    hal,device,core=roots(part,options.pack,options.hal,options.header,options.core)
    targets=spec["selection"]
    require(isinstance(targets,dict) and 1<=len(targets)<=32,"empty vendor device set")
    sources=set()
    hal_modules=set()
    ll_modules=set()
    for physical,kind in targets.items():
        match=re.fullmatch(r"(GPIO|USART|UART|LPUART|SPI|I2C|CAN|FDCAN|ADC|DAC|TIM)(?:\d{1,2}|[A-G])?",physical)
        require(match and kind in ("LL","HAL"),"unsupported vendor API or device")
        module=match[1].lower()
        if kind=="HAL":
            module="uart" if module in ("usart","lpuart") else module
            hal_modules.add(module)
            # Macro paths avoid blocking UART calls, H7's premature EOT close
            # and the C0 HAL's unused DMA branch in polling-only I2C builds.
            macros=(module=="uart" or (name=="stm32h7xx" and module=="spi")
                    or (name=="stm32c0xx" and module=="i2c"))
            if physical not in spec["managed"] or not macros:
                sources.add(name+"_hal_"+module+".c")
        else:
            ll_modules.add("usart" if module=="uart" else module)
    files={}
    notices={}
    def add(group,base,leaf):
        key=group+"/"+leaf
        origin=base/leaf
        require(origin.resolve().is_relative_to(base) and re.fullmatch("[a-zA-Z0-9_./-]+",key)
                and ".." not in key and not any(k.lower()==key.lower() for k in files),
                "invalid/duplicate vendor input "+key)
        files[key]=checked_file(origin)
    # Only one device header is selected. Other packages and startup files
    # in the Cube tree are never exposed as compiler inputs.
    for leaf in [cpu.lower()+".h",name+".h","system_"+name+".h"]:
        add("Device",device,leaf)
    core_name={"stm32c0xx":"cm0plus","stm32g0xx":"cm0plus","stm32f1xx":"cm3","stm32f4xx":"cm4","stm32g4xx":"cm4","stm32h7xx":"cm7"}[name]
    for file in sorted(core.glob("*.h")):
        if file.stem=="core_"+core_name or file.stem.startswith(("cmsis_","mpu_armv7","cachel1_armv7","pac_armv81")):
            add("Core",core,file.name)
    require("Core/core_"+core_name+".h" in files,"CMSIS core header missing")
    if hal_modules:
        # Type declarations for DMA handles do not enable the DMA driver or register any IRQ.
        headers=["rcc","gpio","dma"]+sorted(hal_modules-{"rcc","gpio","dma"})
        guard="__"+name.upper()+"_HAL_CONF_H"
        config=["/* SSRTOS local build settings. No vendor startup or timebase. */",
                "#ifndef "+guard,"#define "+guard,"#define HAL_MODULE_ENABLED",
                "#define USE_RTOS 0U","#define assert_param(expr) ((void)0U)"]
        config+=["#define HAL_"+m.upper()+"_MODULE_ENABLED" for m in sorted(hal_modules)]
        config+=['#include "'+name+"_hal_"+m+'.h"' for m in headers]
        config+=["#endif",""]
        files["Config/"+name+"_hal_conf.h"]="\n".join(config).encode()
    for leaf in sorted(sources):
        add("Sources",hal.parent/"Src",leaf)
    # Keep headers transitively named by the modules (also inactive #if
    # branches). Do not crawl the vendor project or run a preprocessor.
    wanted={name+"_ll_"+m+".h" for m in ll_modules}
    if hal_modules:
        wanted.add(name+"_hal.h")
    selected=set()
    def collect(data):
        for inc in re.findall(rb'(?m)^\s*#\s*include\s*["<]([A-Za-z0-9_/.-]+\.h)[">]',data):
            s=inc.decode("ascii")
            if (s.startswith(name+"_") or s.startswith("Legacy/")) and "_hal_conf." not in s and (hal/s).is_file():
                wanted.add(s)
    for data in files.values():
        collect(data)
    while wanted:
        leaf=wanted.pop()
        if leaf in selected:
            continue
        selected.add(leaf)
        add("HAL",hal,leaf)
        collect(files["HAL/"+leaf])
    for key,base in [("HAL",hal),("Device",device),("Core",core)]:
        notices[key]={"terms":"NOASSERTION","redistribute":False}
        for p in [base,base.parent,base.parent.parent]:
            notice=inventory.license_info(p)
            if "notice" in notice:
                add("Notices/"+key,p,notice["notice"])
                notices[key]=notice
                break
    manifest=dict(schema=1,part=part,define=cpu,selection=targets,
                  managed=sorted(spec["managed"]),sources=sorted(sources),
                  use="project-local inputs. Review all upstream terms before redistribution",
                  licenses=notices,files={k:digest(v) for k,v in files.items()})
    encoded=encode(manifest)
    revision=digest(encoded)
    files["manifest.json"]=encoded
    prefix="drivers/stm32/"+revision[:16]
    includes=[prefix+"/"+k for k in ("Config","HAL","Device","Core") if any(x.startswith(k+"/") for x in files)]
    result=dict(prefix=prefix,includes=includes,sha256=revision,file_count=len(files),licenses=notices,
                sources=[prefix+"/Sources/"+s for s in sorted(sources)],written=False)
    if options.out:
        require(options.generation==revision,"local driver inputs changed since preview")
        root=options.out.resolve(strict=True)
        require(root.is_dir() and (root/"hardware.toml").is_file(),"choose an SSRTOS project")
        dest=root/prefix
        require(dest.resolve()==dest,"refusing redirected vendor tree")
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.exists():
            require(all(checked_file(dest/k)==v for k,v in files.items()) and
                    {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}==files.keys(),
                    "local vendor snapshot modified, keep changes and choose a new revision")
        else:
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                stage=Path(tmp)/"payload"
                for k,v in files.items():
                    target=stage/k
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with target.open("xb") as f:
                        f.write(v)
                require(not dest.exists(),"vendor destination changed during install")
                stage.rename(dest)
            result["written"]=True
    return result
