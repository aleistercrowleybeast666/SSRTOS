"""Offline F1 counters, F4/G4/H7 calendars, and Protected write grants."""
import argparse
from pathlib import Path
import re
import subprocess
import tomllib

from arm_fixture import build,command,device_source,need,policy,suite
from clock_build import preview

C="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    uint32_t seconds = 0u;
    SsResult status = ss_driver_rtc_set_start(SS_DEVICE_RTC, 1704067200u);
    if (status != SS_OK) { return; }
    do
    {
        if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
        status = ss_driver_rtc_set_status(SS_DEVICE_RTC);
    } while (status == SS_WOULD_BLOCK);
    if (status != SS_OK) { return; }
    for (;;)
    {
        if (ss_driver_rtc_read_try(SS_DEVICE_RTC, &seconds) != SS_OK) { return; }
        if (ss_kernel_time_sleep(5u) != SS_OK) { return; }
    }
}
"""
RS="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    if HANDLE_RTC.rtc_set_start(1_704_067_200).is_err(){return}
    if ss::sleep(10).is_err()||HANDLE_RTC.rtc_set_status().is_err(){return}
    while HANDLE_RTC.rtc_read_try().is_ok(){
        if ss::sleep(5).is_err(){return}
    }
}
"""
RO="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    loop{
        let _=HANDLE_RTC.rtc_read_try();
        if ss::sleep(10).is_err(){return}
    }
}
"""


def fixture(board,mode):
    source=device_source(board)
    cfg=tomllib.loads(source)
    protected=mode=="protected"
    writable=mode!="reader"
    options=dict(kernels={"RTC":"LSI"})
    if protected or mode=="reader":
        options=dict(lse_hz=32768,kernels={"RTC":"LSE"})
    plan=preview(cfg["mcu"],dict(source="HSI",cpu_hz=cfg["cpu_hz"],options=options),"solve")
    hw=re.sub(r"(?m)^cpu_hz\s*=.*$","",source)+plan["toml"]+f"""
[[devices]]
name="RTC"
settings={{init=1,allow_set={int(writable)}}}
"""
    rights='"read","write"' if writable else '"read"'
    grant=f'    {{device="RTC",rights=[{rights}],exclusive=true}}'
    name="client.c" if mode=="standard" else "client.rs"
    app=policy("utc",name,grant,protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    return {"hardware.toml":hw,"system.toml":app,name:C if name.endswith(".c") else RS if writable else RO}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode)
    test=key=="g474_protected"
    if test:
        path.mkdir()
        for name,value in files.items():
            (path/name).write_text(value,"utf8")
        for name,old,new,err in [
            ("hardware.toml","allow_set=1","allow_set=0","RTC supports read"),
            ("hardware.toml","allow_set=1","allow_set=2","RTC allow_set"),
            ("hardware.toml","allow_set=1","allow_set=1,clear_backup=1","unsupported peripheral"),
            ("hardware.toml",'RTC = "LSE"',"","select RTC"),
            ("system.toml","exclusive=true","exclusive=false","explicit exclusive"),
            ("system.toml",'rights=["read","write"]','rights=["read"]',"explicit exclusive")
        ]:
            file=path/name
            assert old in files[name],files[name]
            file.write_text(files[name].replace(old,new,1),"utf8")
            command("validate",path,reject=err)
            file.write_text(files[name],"utf8")
    reasons={i:("device table mismatch",) for i in (0,2,4,7,8,10,12)}
    result=build(path,files,("DEVICES",list(reasons),reasons) if test else None,record=test)
    if mode=="protected":
        # At the required O0 profile, check real calls. A different enabled
        # driver must never be needed to link the RTC cancellation path.
        code=subprocess.check_output(["arm-none-eabi-objdump","-Cd",path/".ss/build/firmware.elf"]).decode()
        for target in ["cancel_transfers","revoke_rtc","rtc::Request::revoke","transfers_pending"]:
            need(any(re.search(r"\bbl(?:\.w)?\s+",line) and target+">" in line for line in code.splitlines()),
                 ("missing RTC cancellation call",target))
        result["revoke_calls"]="PASS"
    clocks=command("platform",path)["clocks"]
    hz=clocks["peripheral_hz"]["RTC"]
    need(hz==((40000 if board=="f103" else 32000) if mode=="standard" else 32768),"RTC rate")
    result.update(input_hz=hz,permission="read" if mode=="reader" else "exclusive read/write")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","f407_standard","g474_standard","h743_standard",
           "g474_protected","h743_protected","f407_protected","f103_reader"],one,args.out,3)
