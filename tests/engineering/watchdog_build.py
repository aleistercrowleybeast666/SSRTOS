"""Build only. Never start an irreversible hardware watchdog on a board."""
from pathlib import Path
import argparse
import subprocess

from arm_fixture import build,command,device_source,need,policy,suite

C="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    for (;;)
    {
        uint32_t status = 0u;
        if (ss_driver_watchdog_status(SS_DEVICE_IWDG, &status) != SS_OK) { return; }
        if (ss_driver_watchdog_status(SS_DEVICE_WWDG, &status) != SS_OK) { return; }
        if (ss_driver_watchdog_refresh_try(SS_DEVICE_IWDG) != SS_OK) { return; }
        if (ss_kernel_time_sleep(2u) != SS_OK) { return; }
    }
}
"""
RS="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    while HANDLE_IWDG.watchdog_status().is_ok() && HANDLE_WWDG.watchdog_status().is_ok(){
        if ss::sleep(2).is_err(){return}
    }
}
"""


def fixture(board,mode):
    protected=mode=="protected"
    manual=not protected
    advanced=board in ("g474","h743")
    hw=device_source(board)+f"""
[[devices]]
name="IWDG"
settings={{init=1,manual={int(manual)},prescaler=16,reload=2000}}

[[devices]]
name="WWDG"
settings={{init=1,prescaler={64 if advanced else 8},reload=127,window=99}}
"""
    rights='"read","write"' if manual else '"read"'
    grant=f"""    {{device="IWDG",rights=[{rights}],exclusive=true}},
    {{device="WWDG",rights=["read"],exclusive=true}}"""
    name="client.c" if manual else "client.rs"
    content=policy("supervision",name,grant,protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    if mode=="both":
        content+='\n[services]\nwatchdog_ticks=50\nwatchdog_apps=["client"]\n'
    return {"hardware.toml":hw,"system.toml":content,name:C if manual else RS}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode)
    test=key=="g474_protected"
    if test:
        path.mkdir()
        for name,value in files.items():
            (path/name).write_text(value,"utf8")
        for name,old,new,err in [
            ("hardware.toml","manual=0","manual=1","Protected reserves"),
            ("hardware.toml","reload=2000","reload=4096","prescaler"),
            ("hardware.toml","prescaler=64","prescaler=63","prescaler"),
            ("hardware.toml","window=99","window=128","window"),
            ("hardware.toml","window=99","window=66,prescaler_extra=1","unsupported peripheral"),
            ("system.toml",'rights=["read"]','rights=["read","write"]',"watchdog status"),
            ("system.toml",'rights=["read"]','rights=["manage"]',"watchdog status")
        ]:
            file=path/name
            assert old in files[name]
            file.write_text(files[name].replace(old,new,1),"utf8")
            command("validate",path,reject=err)
            file.write_text(files[name],"utf8")
    reasons={i:("device table mismatch",) for i in (0,4,7,18,20,22)}
    # Adjacent enum tag can be outside the installed variant list.
    reasons[16]=("invalid device kind","device table mismatch")
    result=build(path,files,("DEVICES",list(reasons),reasons) if test else None,record=test)
    status=command("platform",path)["watchdogs"]
    need(len(status)==2 and status[1]["refresh"]=="platform_tick","window supervision")
    need(status[0]["refresh"]==("platform_tick" if mode=="protected" else "application"),"owner")
    if mode=="both":
        out=path/".ss/build"
        nm=subprocess.check_output(["arm-none-eabi-nm",out/"firmware.elf"])
        need(b"ss_service_watchdog_status" in nm and b"ss_driver_watchdog_status" in nm,"service/device ABI")
    result.update(watchdogs=status,software_monitor=mode=="both")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","f407_standard","g474_both","h743_standard",
           "g474_protected","h743_protected","f407_protected"],one,args.out,3)
