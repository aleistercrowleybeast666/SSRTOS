"""Exercise the FMC RTL-independent configuration and linked ARM tables. No board traffic."""
import argparse
from pathlib import Path
import json
import re
import tomllib
from arm_fixture import ROOT, build, command, device_source, need, policy, suite
from clock_build import preview

PADS=tomllib.loads((ROOT/"platform/database/stm32h743zi.toml").read_text("utf8"))["FMC"]["pins"]
TIMING=(ROOT/"tests/host/fixtures/sdram.toml").read_text("utf8")
GRANT='  {device="FMC",rights=["read","write"],first=0,last=4095,exclusive=true}'
C="""#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    SsRegion span = {0u, 4096u};
    uint32_t sample = 0u;
    const SsId id = SS_DEVICE_FMC;
    if (ss_driver_sdram_window(id, SS_SDRAM_READ | SS_SDRAM_WRITE, &span) != SS_OK) { return; }
    if (ss_driver_sdram_write_word(id, 4092u, UINT32_C(0x5a55aa5a)) != SS_OK) { return; }
    (void)ss_driver_sdram_read_word(id, 4092u, &sample);
}
"""
RUST="""#![no_std]

#[no_mangle]
pub extern "C" fn Client_Run() {
    let d=ss::driver::Device(0);
    if d.sdram_window(3,0,4096).is_ok() && d.sdram_write_word(4092,0x5a55aa5a).is_ok() {
        let _=d.sdram_read_word(4092);
    }
}
"""

def fixture(key):
    source="client.rs" if key.endswith("_rs") else "client.c"
    system=policy(key,source,GRANT,False)
    mark,bank,width,_=key.split("_")
    chip,package={"zi":"ZIT6 LQFP144","ig":"IGT6 LQFP176","bi":"BIT6 LQFP208","zg":"ZGT6 LQFP144"}[mark].split()
    hw=device_source("h743").replace("ZIT6",chip).replace("LQFP144",package)
    if chip[1]=="G":
        hw=hw.replace("2097152","1048576")
    t=TIMING.replace("bank = 1","bank = "+bank).replace("width = 16","width = "+width)
    if mark in ("ig","bi"):
        target=dict(source="PLL_HSE",cpu_hz=400000000,hse_hz=8000000,
                    options=dict(confirm_ldo=True,pll2={"m":2,"n":80,"p":4,"q":4,"r":4},
                                 tolerance_ppm=100,kernels={"FMC":"PLL2R"}),
                    peripheral_hz={"FMC":80000000})
        result=preview("STM32H743"+chip,target,"solve")
        clock=result["toml"]
        cpu=clock.splitlines()[0]
        hw=re.sub(r"(?m)^cpu_hz\s*=.*$",cpu,hw,count=1)+"\n"+clock[len(cpu):]+"\n"
        t=t.replace("32000000","50000000")+"\nread_pipe=1\nread_burst=1\n"
    names=["A"+str(i) for i in range(12)]+["D"+str(i) for i in range(int(width))]
    names+=["BA0","BA1","SDCLK","SDNRAS","SDNCAS","SDCKE"+str(int(bank)-1),"SDNE"+str(int(bank)-1),
            "SDNWE","NBL0"]
    if width=="16":
        names.append("NBL1")
    case={k:v for k,v in PADS.items() if k!=("PA7" if bank=="1" else "PC0") and v[4:] in names}
    need(len(names)==len(case),"test pad count")
    hw+="\n"+t+"\n[pins]\n"+"".join(f'{k}="{v}"\n' for k,v in case.items())+f"""
[[devices]]
name="FMC"
pins={json.dumps(list(case))}
settings={{init=1}}
"""
    return {"hardware.toml":hw,"system.toml":system,source:C if source.endswith(".c") else RUST}

def reject(path,files):
    path.mkdir()
    for k,s in files.items():
        (path/k).write_text(s,"utf8")
    tests=[
        ("hardware",'"PG8", ',"","SS210"),
        ("hardware",'"PC0", ','"PC0", "PA7", ',"SS210"),
        ("hardware",'bank = 1','bank = 2',"SS210"),
        ("hardware",'width = 16','width = 32',"SS210"),
        ("hardware",'refresh_cycles = 4096','refresh_cycles = 2048',"SS210"),
        ("hardware",'cas = 2','read_pipe = 3\ncas = 2',"SS210"),
        ("hardware",'cas = 2','tolerance_ppm = 5000\ncas = 2',"SS210"),
        ("hardware",'settings={init=1}','settings={init=1}\ndma="DMA1_Stream0"',"SS208"),
        ("system",GRANT,"","SS208"),
        ("system","exclusive=true","exclusive=false","SS316"),
        ("system","first=0","first=1","SS316"),
        ("system","last=4095","last=4094","SS316"),
        ("system","last=4095","last=8388611","SS316"),
        ("system",'["read","write"]','["dma"]',"SS316"),
        ("system","enforce_permissions = true","enforce_permissions = false","SS208")
    ]
    for name,a,b,reason in tests:
        k=name+".toml"
        need(a in files[k],a)
        changed=files[k].replace(a,b,1)
        if '"PA7"' in b:
            changed=changed.replace("[pins]",'[pins]\nPA7="FMC_SDNWE"')
        (path/k).write_text(changed,"utf8")
        command("validate",path,reject=reason)
        (path/k).write_text(files[k],"utf8")
    (path/"system.toml").write_text(policy("fmc_protected","client.c",GRANT,True),"utf8")
    command("validate",path,reject="No MPU mapping")
    return len(tests)+1

def check(path,key):
    files=fixture(key)
    first=key=="zi_1_16_c"
    count=reject(path,files) if first else 0
    mutations=("FMC_PLAN",range(0,76,4),"FMC SDRAM startup") if first else None
    result=build(path,files,mutations,record=first)
    plan=json.loads((path/".ss/build/image.json").read_bytes())["sdram"]
    need(plan["pins_validated"] and plan["startup_enabled"] and not plan["linked_bytes"],plan)
    need(plan["fmc_source_hz"]==(64000000 if key[0]=="z" else 80000000) and
         plan["controller_selector"]==(0 if key[0]=="z" else 2),plan)
    result.update(plan=plan,negative=count)
    return result

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(("zi_1_16_c","zg_2_8_rs","ig_1_8_c","bi_2_16_rs"),check,args.out)
