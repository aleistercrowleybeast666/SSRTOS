"""Package/density cross builds. Real C code, permissions, ISR and firmware audit. No I/O."""
import argparse
from pathlib import Path
import re
import sys
import tomllib

from arm_fixture import ROOT, build, command, policy, suite, need
from uart_build import SOURCE, device
sys.path.insert(0,str(ROOT/"tools/stm32"))
import variants

COMPACT={"c031","c071","g071"}
WITH_PROTECTION={"f407","g474","h743"}
PARTS={d["mcu"]:d for d in variants.entries()}


def qualified(entry):
    return entry["driver"] in WITH_PROTECTION and entry["timer"] is not None


def qualified_fixture(entry):
    return qualified(entry) and not (entry["g4_category"]==2 and entry["flash_bytes"]==32768)


def prepare(path,part,protected):
    entry=PARTS[part]
    family=entry["driver"]
    command("new",path,"minimal","--mcu",part)
    base=(path/"hardware.toml").read_text("utf8")
    need(tomllib.loads(base)["package"]==entry["package"],"starter package")
    check=command("assess",path)
    need(check["variant"]["mcu"]==part and check["variant"]["flash_bytes"]==entry["flash_bytes"]
         and check["artifact"]["status"]=="UNKNOWN" and check["physical"]["status"]=="UNKNOWN"
         and check["protected"]["adapter"]==qualified(entry),"profile mismatch")
    if entry["timer"]=="TIM2":
        need(check["budget_timer"]==["TIM2",28],"wrong compare selection")
    text=base.split("devices =")[0].split("[pins]")[0].strip()
    text=re.sub(r"flash_bytes = \d+",f'flash_bytes = {entry["flash_bytes"]}',text)
    if (clock:=entry["clock"]) in ("f401","f411"):
        # Exercise the real clock plan, not only the 16 MHz reset path.
        mhz,scale,wait=(84,2,2) if clock=="f401" else (100,1,3)
        text=re.sub(r"cpu_hz = \d+",f"cpu_hz = {mhz*1000000}",text)
        text+=f"""
[clock]
source="PLL_HSI"
pll={{m=8,n={mhz},div=2}}
apb1_div=2
apb2_div=1
ahb_div=1
voltage_scale={scale}
flash_wait_states={wait}
options={{vdd_min_mv=2700}}
"""
    if family in COMPACT:
        sys_hz=64_000_000 if family=="g071" else 48_000_000
        text=re.sub(r"cpu_hz = \d+",f"cpu_hz = {sys_hz}",text)
        text+='\n[clock]\nvoltage_scale=1\nahb_div=1\napb1_div=1\napb2_div=1\n'
        text+=('source="PLL_HSI"\npll={m=1,n=8,div=2}\nflash_wait_states=2\n' if family=="g071"
               else 'source="HSI"\nflash_wait_states=1\n')
    lines,port=device(family,"USART1")
    hw=text+"\n\n[pins]\n"+"\n".join(lines)+"\n\n"+port
    grants='    {device="USART1",rights=["read","write"],exclusive=true}'
    app=SOURCE.replace("INPUTS","SS_DEVICE_USART1")
    if not protected:
        last=0x08000000+entry["flash_bytes"]-1
        hw+='\n[[devices]]\nname="FLASH"\nsettings={init=1}\n'
        grants+=f',\n    {{device="FLASH",first={last-3},last={last},rights=["read"],exclusive=true}}'
        app=app.replace("    const SsId",f"""    uint32_t value;
    if (ss_driver_flash_read(SS_DEVICE_FLASH, 0x{last-3:08x}u, &value) != SS_OK)
    {{
        return;
    }}
    const SsId""")
    sysfile=policy("variants","port.c",grants,protected).replace("stack_bytes = 16384","stack_bytes = 2048")
    if protected and entry["g4_category"]==2:
        sysfile=sysfile.replace("ram_bytes = 32768","ram_bytes = 4096").replace("flash_bytes = 32768","flash_bytes = 4096")
    return {"hardware.toml":hw,"port.c":app,"system.toml":sysfile}


def run(path,key):
    part,mode=key.split("_")
    if mode=="protected" and PARTS[part]["g4_category"]==2:
        command("new",path,"protected_small","--mcu",part)
        files={p.name:p.read_text("utf8") for p in path.iterdir() if p.suffix in (".toml",".c")}
    else:
        files=prepare(path,part,mode=="protected")
    return build(path,files)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--family",help="comma separated core groups or full ordering codes")
    parser.add_argument("--sample",action="store_true")
    parser.add_argument("--jobs",type=int,default=3)
    parser.add_argument("--mode",choices=("standard","protected","both"),default="both")
    args=parser.parse_args()
    cases=[]
    requested=set(args.family.upper().split(",")) if args.family else set()
    if requested-set(PARTS)-{x[5:9] for x in PARTS}:
        parser.error("unrecognized variant or group")
    for part,spec in PARTS.items():
        if requested and part not in requested and part[5:9] not in requested:
            continue
        if args.sample and part not in ("STM32F103CBT6","STM32F405RGT6","STM32G474CBT6","STM32H743ZGT6"):
            continue
        if args.mode!="protected":
            cases.append(part+"_standard")
        if args.mode!="standard" and qualified_fixture(spec):
            cases.append(part+"_protected")
    need(bool(cases),"no order codes selected")
    suite(cases,run,args.out,args.jobs)
