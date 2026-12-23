"""Cross-build SDIO/SDMMC streams. No media or debug-probe access, never flash these images."""
import argparse
import re
import subprocess
import sys
from pathlib import Path
from arm_fixture import ROOT, build, command, device_source, need, suite
sys.path.insert(0, str(ROOT/"scripts"))
from dual_media import CARD, CARD_PINS, TWIN, device_schedule, native

CASES = ("f407_one", "h743_one", "f407_pio", "h743_pio", "h743_dma", "h743_rust")
C = """#include "ss_services.h"
#include "ss_kernel.h"

void Card_Run(void)
{
    uint8_t bytes[512u * SS_STORAGE_CARD_MAX_BLOCKS] = { 0u };
    const uint32_t count = SS_STORAGE_CARD_MAX_BLOCKS;
    const uint32_t op = SS_STORAGE_WRITABLE ? SS_MEDIA_PROGRAM : SS_MEDIA_READ;
    SsResult status = ss_driver_card_try(SS_STORAGE_DEVICE, op, 8u, count,
        SS_STORAGE_WRITABLE ? bytes : NULL);
    for (uint32_t n = 0u; n < 100000u && status == SS_WOULD_BLOCK; ++n)
    {
        status = ss_driver_card_try(SS_STORAGE_DEVICE, op | SS_MEDIA_POLL, 8u, count,
            SS_STORAGE_WRITABLE ? NULL : bytes);
    }
    if (status == SS_WOULD_BLOCK)
    {
        (void)ss_driver_card_try(SS_STORAGE_DEVICE, op | SS_MEDIA_CANCEL, 8u, count, NULL);
    }
    for (;;) { (void)ss_kernel_job_complete(); }
}
"""
RUST = """#![no_std]
include!(env!("SS_APP_CONFIG"));
use ss::driver::CardAction;

#[no_mangle]
pub extern "C" fn Card_Run() -> ! {
    let mut bytes=[0; 1024];
    let card=HANDLE_SDMMC1;
    if card.card_try(CardAction::Read, 8, 2, None)==Err(ss::Error::WOULD_BLOCK) {
        for _ in 0..100000 {
            if card.card_try(CardAction::PollRead, 8, 2, Some(&mut bytes))!=Err(ss::Error::WOULD_BLOCK) {
                break;
            }
        }
        let _=card.card_try(CardAction::CancelRead, 8, 2, None);
    }
    loop { let _ = ss::complete(); }
}
"""

def files_for(key):
    board,case=key.split("_")
    dma=case in ("dma","rust")
    write=case in ("dma","pio")
    count={"one":1, "pio":3, "dma":4, "rust":2}[case]
    controller="SDIO" if board=="f407" else "SDMMC1"
    hardware=device_source(board)+'\n[pins]\n'+(CARD_PINS+CARD).replace("SDMMC1",controller)
    if not write:
        hardware=hardware.replace(", write_blocks = 1","")
    if count>1:
        extra=f", max_blocks = {count}" + (", idma = 1" if dma else "")
        hardware=hardware.replace("read_blocks = 1","read_blocks = 1"+extra)
    s=device_schedule((TWIN/"system.toml").read_text("utf8"),two_devices=False)
    if not write:
        s=s.replace("write = true","write = false")
    system=native(s,"samples","card",controller,8,15,write)
    if case in ("one","rust"):
        system=system.replace('"Protected"','"Standard"').replace('opt = "0"','opt = "s"')
        system=system.replace("impact = true","impact = false").replace("lean = true","lean = false")
    source="card.rs" if case=="rust" else "card.c"
    system=system.replace('sources = ["card.c"]',f'sources = ["{source}"]')
    system=system.replace('rt_class = "SoftRt"\nflash_bytes = 8192','rt_class = "SoftRt"\nflash_bytes = 16384',1)
    files={"system.toml":system, "hardware.toml":hardware,source:RUST if case=="rust" else C}
    for name in ("control.c","audit.c"):
        files[name]=(TWIN/name).read_text("utf8")
    return files

def one(path,key):
    files=files_for(key)
    tests=[]
    if key=="h743_dma":
        tests=[("max_blocks = 4","max_blocks = 5","max_blocks"),
               ("max_blocks = 4","max_blocks = 0","max_blocks"),
               ("idma = 1","idma = 2","idma"),
               ("ram_bytes = 524288",'ram_bytes = 131072\nram_bank = "DTCM"',"idma")]
    if key=="f407_pio":
        tests=[("max_blocks = 3","max_blocks = 3, idma = 1","idma")]
    if tests:
        path.mkdir()
        for name,content in files.items():
            (path/name).write_text(content,"utf8")
        for before,after,why in tests:
            need(before in files["hardware.toml"],before)
            (path/"hardware.toml").write_text(files["hardware.toml"].replace(before,after,1),"utf8")
            command("validate",path,reject=why)
    result=build(path,files,("DEVICES",[8,9],"device table mismatch"),record=key=="h743_dma")
    elf=path/".ss/build/firmware.elf"
    nm=subprocess.check_output(["arm-none-eabi-nm","-S",elf]).decode().replace("\r","")
    lines=re.findall(r"^([0-9a-f]+) ([0-9a-f]+) [Bb] ss_card_staging$",nm,re.M)
    demangled=subprocess.check_output(["arm-none-eabi-nm","-C",elf]).decode()
    writes=[s for s in demangled.splitlines() if "::sd::" in s and "::transmit" in s]
    if result["mode"]=="Protected":
        need(writes,"write path was not linked")
    dma=key in ("h743_dma","h743_rust")
    need(len(lines)==int(dma),(key,[s for s in nm.splitlines() if "ss_card_staging" in s]))
    if dma:
        addr,span=(int(s,16) for s in lines[0])
        need(addr%32==0 and 0x24000000<=addr<=0x24080000-span and
             span==dict(h743_dma=2048,h743_rust=1024)[key],"bad staging")
        result["idma"]={"address":addr,"bytes":span}
    result["negative"]=len(tests)
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--case",choices=CASES)
    args=p.parse_args()
    suite([args.case] if args.case else CASES,one,args.out,3)
