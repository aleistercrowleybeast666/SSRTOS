"""Cross-link opt-in internal data storage. Never flash, reset or connect."""
import argparse
import json
import re
from pathlib import Path
from arm_fixture import build, command, device_source, need, policy, suite

# Both cross-link fixtures default to a read and return. These are not
# distributable flash writers or a prescription for a real board partition.
C="""#include "ss_config.h"
#include "ss_driver.h"
static volatile uint32_t request;
void Client_Run(void)
{
    SsFlashLayout area;
    uint32_t words[8] = {0x5312u};
    uint32_t value = 0;
    const SsId id = SS_DEVICE_FLASH;
    if (ss_driver_flash_layout(id, &area) != SS_OK) { return; }
    if (ss_driver_flash_data_read(id, area.start, &value) != SS_OK) { return; }
    if (request == 1 && ss_driver_flash_erase_start(id, area.start) == SS_OK) {
        (void)ss_driver_flash_complete_try(id);
    }
    if (request == 2 && ss_driver_flash_program_start(id, area.start, words,
            (area.program_bytes + 3u) / 4u) == SS_OK) {
        (void)ss_driver_flash_complete_try(id);
    }
}
"""
RUST="""#![no_std]
use core::sync::atomic::{AtomicU32, Ordering};
static REQUEST: AtomicU32 = AtomicU32::new(0);
#[no_mangle]
pub extern "C" fn Client_Run() {
    let d=ss::driver::Device(0);
    if let Ok(p)=d.flash_layout() {
        if d.flash_data_read(p.start).is_err(){return}
        let words=[0x5312;8];
        match REQUEST.load(Ordering::Relaxed) {
            1=>{let _=d.flash_erase_start(p.start);}
            2=>{let _=d.flash_program_start(p.start,&words[..p.program_bytes.div_ceil(4) as usize]);}
            _=>return
        }
        let _=d.flash_complete_try();
    }
}
"""
# KiB of image, start and size. The final flag selects same-bank maintenance.
CASES={"f103_c":(60,60,4,1),"f407_c":(128,384,128,1),"f407_rs":(64,64,64,1),
       "g474_rs":(128,256,4,0),"g474_c":(128,128,2,1),
       "h743_c":(128,1920,128,0),"h743_rs":(128,128,128,1)}

def fixture(key, protected=False):
    board,ext=key.split("_")
    image,first,size,maint=CASES[key]
    name="client."+ext
    hw=re.sub(r"flash_bytes = \d+",f"flash_bytes = {1024*image}",device_source(board))
    hw=hw.replace("dcache = true","dcache = false")
    first=0x08000000+first*1024
    size*=1024
    hw+=f"""
[[devices]]
name = "FLASH"
settings = {{ init=1, write_start={first}, write_bytes={size}, maintenance={maint}, vdd_min_mv=3000 }}
"""
    grant=f'  {{device="FLASH",rights=["read","write"],first={first},last={first+size-1},exclusive=true}}'
    sy=policy("nv_"+key,name,grant,protected).replace("16384","3072")
    if key=="g474_rs" and not protected:
        sy=sy.replace("lean = false","lean = true")
    return {"hardware.toml":hw,"system.toml":sy,name:C if ext=="c" else RUST}

def reject(path):
    path.mkdir()
    files=fixture("h743_c")
    for n,t in files.items():
        (path/n).write_text(t,"utf8")
    h="hardware.toml"
    s="system.toml"
    start=0x8000000+1920*1024
    tests=[
      (h,str(start),str(start+4),"rated Flash"),
      (h,str(start),str(start-4),"complete erase"),
      (h,str(start),str(0x8000000),"firmware reservation"),
      (h,str(start),str(0xffffffff),"rated Flash"),
      (h,str(start),str(0x80f0000),"crosses banks"),
      (h,"write_bytes=131072","write_bytes=4294967295","overflows"),
      (h,"write_bytes=131072","write_bytes=0","rated Flash"),
      (h,"maintenance=0","maintenance=1","requires maintenance"),
      (h,"dcache = false","dcache = true","data cache"),
      (h,"init=1","init=0","explicit init"),
      (h,"vdd_min_mv=3000","vdd_min_mv=2699","2700"),
      (h,", vdd_min_mv=3000","","vdd_min_mv"),
      (s,"exclusive=true","exclusive=false","exclusive read"),
      (s,"first="+str(start),"first="+str(start+4),"exclusive read"),
      (s,'"read","write"','"write"',"exclusive read"),
      (s,"enforce_permissions = true","enforce_permissions = false","permissions"),
      (s,"tick_hz = 1000","tick_hz = 1000\ntickless=true","tick"),
    ]
    for n,needle,repl,expected in tests:
        need(needle in files[n],needle)
        (path/n).write_text(files[n].replace(needle,repl),"utf8")
        command("validate",path,reject=expected)
        (path/n).write_text(files[n],"utf8")
    for n,t in fixture("h743_c",True).items():
        (path/n).write_text(t,"utf8")
    command("validate",path,reject="flat Standard")
    for n,t in fixture("f407_c").items():
        (path/n).write_text(t.replace("priority = 2","priority = 2, period_ticks=5, deadline_ticks=5"),"utf8")
    command("validate",path,reject="maintenance cannot")
    return len(tests)+2

def check(path,key):
    first=key=="h743_c"
    rejected=reject(path) if first else 0
    changes=("FLASH_REGION",range(0,28,4),"internal FLASH data region") if first else None
    result=build(path,fixture(key),changes,record=first)
    part=json.loads((path/".ss/build/image.json").read_bytes())["internal_data"]
    _,start,size,maint=CASES[key]
    expected={"f103":2,"f407":4,"g474":8,"h743":32}
    need(part["bytes"]==size*1024 and part["start"]==0x8000000+start*1024
         and part["rww"]==(not maint) and part["program_bytes"]==expected[key[:4]],part)
    result.update(partition=part,rejected=rejected)
    return result

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path)
    ap.add_argument("--jobs",type=int,default=2)
    args=ap.parse_args()
    suite(tuple(CASES),check,args.out,args.jobs)
