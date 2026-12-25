"""QUADSPI ABI, pin groups, FIFO specialization, cross-build and artifact review only.
No device access. Do not flash write-enabled fixtures onto any target.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tomllib
from arm_fixture import ROOT, build, command, need, policy, suite
from clock_build import preview

IOC=ROOT/"tests/host/fixtures/g474-quad.ioc"
CASES={"g474_ioc":"G474RET6", "g491_pll":"G491RET6","g471_write":"G471VET6",
       "g4a1_rust":"G4A1VET6","g473_id":"G473CBU6", "g484_id":"G484QET6",
       "h750_v":"H750VBT6","h743_id":"H743VIT6"}
C_ID="""#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_driver.h"

static volatile uint32_t s_identity;

void Client_Run(void)
{
    uint32_t value;
    if (ss_driver_qspi_identify(SS_DEVICE_QUADSPI, 0u, &value) == SS_OK)
    {
        s_identity = value;
        (void)ss_driver_qspi_identify(SS_DEVICE_QUADSPI, 1u, &value);
    }
    for (;;) { (void)ss_kernel_time_sleep(100u); }
}
"""
RUST="""#![no_std]
include!(env!("SS_APP_CONFIG"));
use ss::driver::NorAction;
use ss::storage::{Extent,advance_media_try};

#[no_mangle]
pub extern "C" fn Nor_Run() -> ! {
    let port=HANDLE_QUADSPI;
    let mut data=[0;32];
    if port.nor_try(NorAction::Read,0,None)==Err(ss::Error::WOULD_BLOCK) {
        for _ in 0..128 {
            if port.nor_try(NorAction::PollRead,0,Some(&mut data))!=Err(ss::Error::WOULD_BLOCK){
                break;
            }
        }
        let _=port.nor_try(NorAction::CancelRead,0,None);
    }
    let files=[Extent{first:0,count:1}];
    loop {
        for _ in 0..32 { let _=advance_media_try(&files); }
        let _=ss::complete();
    }
}
"""

def prepare(path,key):
    mcu="STM32"+CASES[key]
    if key=="g474_ioc":
        state=command("assess",IOC,"--enable","QUADSPI1")
        need(state["protected"]["starter"]["status"]=="FAIL" and
             state["protected"]["templates"]["serial_nor"]["status"]=="PASS" and
             state["protected_evidence"]["status"]=="UNKNOWN", "raw/service separation")
        args=("new",path,"serial_nor","--ioc",IOC)
        command(*args,"--preview",reject="SS622")
        command(*args,"--enable","QUADSPI","--owner","reader","--preview",reject="SS622")
        command(*args,"--enable","QUADSPI,QUADSPI1","--preview",reject="SS003")
        args+=("--enable","QUADSPI1")
        plan=command(*args,"--preview")
        command(*args,"--review",plan["review"])
    else:
        command("new",path,"serial_nor","--mcu",mcu)
    fs={f.name:f.read_text("utf8") for f in path.iterdir() if f.suffix in (".toml",".c")}
    h,s=fs["hardware.toml"],fs["system.toml"]
    hw=tomllib.loads(h)
    need(hw["mcu"]==mcu and set(hw["pins"].values())=={"QUADSPI_CLK","QUADSPI_BK1_NCS",
         *("QUADSPI_BK1_IO"+str(n) for n in range(4))},"pin selection")
    if key in ("g471_write","g484_id"):
        new=["PE11","PE10","PE12","PE13","PE14","PE15"] if key=="g471_write" else ["PA2","PF10","PF8","PF9","PF7","PF6"]
        for old,pad in zip(("PB11","PB10","PB1","PB0","PA7","PA6"),new):
            h=re.sub(r"\b"+old+r"\b",pad,h)
    if key.endswith("_id"):
        h=re.sub(r"(?m)^nor_blocks = 1\s*$","",h)
        s=policy("identify","client.c",'{device="QUADSPI",first=0,last=64,rights=["read"],exclusive=true}',False)
        fs={"client.c":C_ID}
        for f in path.glob("*.c"):
            f.unlink()  # private temporary tree
    if key=="g491_pll":
        spec=dict(cpu_hz=170000000,source="PLL_HSI",peripheral_hz={"QUADSPI":170000000})
        parts=re.sub(r"(?m)^cpu_hz = .*","",h).split("\n[",1)
        h=parts[0]+"\n"+preview(mcu,spec,"solve")["toml"]+"\n["+parts[1]
    if key=="g471_write":
        h=h.replace("nor_blocks = 1","nor_blocks = 1\nwrite_blocks = 1")
        s=s.replace("write = false","write = true").replace('rights = ["read"]','rights = ["read","write"]')
        fs["nor.c"]=fs["nor.c"].replace("    for (;;)", """    uint8_t bytes[32] = {0u};
    if (ss_driver_nor_try(SS_STORAGE_DEVICE, SS_MEDIA_PROGRAM, 0u, bytes, 32u) != SS_WOULD_BLOCK ||
        ss_driver_nor_try(SS_STORAGE_DEVICE, SS_MEDIA_PROGRAM | SS_MEDIA_CANCEL, 0u, NULL, 0u) != SS_OK)
    {
        return;
    }
    for (;;)""")
    if key=="g4a1_rust":
        s=s.replace('"Protected"','"Standard"').replace('opt = "0"','opt = "s"')
        s=s.replace("impact = true","impact = false").replace("lean = true","lean = false")
        s=s.replace("nor.c","nor.rs").replace("flash_bytes = 8192","flash_bytes = 16384")
        fs.pop("nor.c")
        (path/"nor.c").unlink()
        fs["nor.rs"]=RUST
    fs.update({"hardware.toml":h,"system.toml":s})
    for name,body in fs.items():
        (path/name).write_text(body,"utf8")
    command("validate",path)
    rates=command("platform",path)["clocks"]
    freq=170000000 if key=="g491_pll" else 64000000 if key.startswith("h7") else 16000000
    need(rates["peripheral_hz"]["QUADSPI"]==freq and rates["storage_hz"]["QUADSPI.SCK"]==1000000,
         "incorrect QSPI clock")
    if key=="g491_pll":
        command("new",path.parent/"bad_case","serial_nor","--mcu","STM32G491KCU6","--preview",reject="SS015")
        for old,new in [('PA6','PA3'),('PB1','PD1')]:
            broken=h.replace('PA6 = "QUADSPI_BK1_IO3"','PA3 = "QUADSPI_CLK"').replace('"PA6"','"PA3"') if old=='PA6' else h.replace(old,new)
            need(broken!=h,"pin fixture drift")
            (path/"hardware.toml").write_text(broken,"utf8")
            command("validate",path,reject="SS2")
        (path/"hardware.toml").write_text(h,"utf8")
    return fs,freq

def one(path,key):
    files,freq=prepare(path,key)
    table=("DEVICES",[4,5],"device table mismatch") if key in ("g474_ioc","g471_write","g473_id") else None
    if key=="g491_pll":
        table=("CLOCK_STEPS",[0,8,12],"clock table differs")
    row=build(path,files,table,record=key=="g474_ioc")
    out=path/".ss/build"
    nm=subprocess.check_output(["arm-none-eabi-nm","-C",out/"firmware.elf"]).decode()
    id_only=key.endswith("_id")
    need((" ss_driver_qspi_identify" in nm)==id_only and (" ss_driver_media_try" in nm)!=id_only,
         key+" raw and managed ABI mismatch")
    if row["mode"]=="Protected":
        need(("::next_write" in nm)==(key=="g471_write") and not re.search(r"::quad::.*::identify",nm),key+" write/identify path")
    pins=tomllib.loads(files["hardware.toml"])["pins"]
    row.update(kernel_hz=freq,serial_hz=1000000,pins=pins,access="identify" if id_only else
               "write-build-only" if key=="g471_write" else "read",raw_abi=id_only,
               rejections=3 if key=="g474_ioc" or key=="g491_pll" else 0)
    return row

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--case",action="append",choices=CASES)
    p.add_argument("--jobs",type=int,default=2)
    p.add_argument("--prepare",action="store_true")
    args=p.parse_args()
    if args.prepare:
        need(not args.out,"--prepare does not create evidence")
    suite(args.case or list(CASES),prepare if args.prepare else one,args.out,args.jobs)
