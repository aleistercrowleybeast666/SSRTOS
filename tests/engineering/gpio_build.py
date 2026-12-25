"""GPIO setup and two EXTI lines on a shared vector. No connected hardware."""
import argparse
from pathlib import Path
from arm_fixture import build,command,device_source,policy,suite,tamper

C="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    for (;;)
    {
        uint32_t level;
        const SsResult status = ss_driver_gpio_edge_try(SS_DEVICE_GPIOB, 6u, &level);
        if (status == SS_OK)
        {
            if (ss_driver_gpio_write(SS_DEVICE_GPIOB, 8u, level) != SS_OK) { return; }
        }
        else if (status != SS_WOULD_BLOCK) { return; }
        if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
    }
}
"""
RUST="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    loop {
        if let Ok(level)=HANDLE_GPIOA.gpio_edge_try(7) {
            if HANDLE_GPIOB.set_pin(8,level).is_err(){return}
        }
        if ss::sleep(1).is_err(){return}
    }
}
"""


def fixture(board,protected):
    hw=device_source(board)+"""
[pins]
PA7="GPIO_Input"
PB6="GPIO_Input"
PB8="GPIO_Output"

[[devices]]
name="GPIOA"
pins=["PA7"]
settings={init=1,falling=128,pull_down=128}

[[devices]]
name="GPIOB"
pins=["PB6","PB8"]
settings={init=1,rising=64,falling=64,pull_up=64,speed_medium=256,open_drain=256,initial_high=256}
"""
    grants="""    {device="GPIOA",first=7,last=7,rights=["read"],exclusive=true},
    {device="GPIOB",first=6,last=6,rights=["read"],exclusive=true},
    {device="GPIOB",first=8,last=8,rights=["write"],exclusive=true}"""
    code="client.c" if board in ("f103","f407") else "client.rs"
    sys=policy("edge",code,grants,protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    return {"hardware.toml":hw,"system.toml":sys,code:C if code.endswith(".c") else RUST}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode=="protected")
    audit=key=="f407_standard"
    if audit:
        path.mkdir()
        for name,body in files.items():
            (path/name).write_text(body,"utf8")
        for name,old,new,label in [
            ("hardware.toml","falling=128","rising=65536","EXTI"),
            ("hardware.toml","rising=64","rising=256","EXTI"),
            ("hardware.toml","open_drain=256","open_drain=64","open_drain"),
            ("hardware.toml","pull_up=64","pull_up=64,pull_down=64","pulls"),
            ("hardware.toml","speed_medium=256","speed_high=256,speed_low=256","speed"),
            ("system.toml","exclusive=true","exclusive=false","EXTI")]:
            (path/name).write_text(files[name].replace(old,new,1),"utf8")
            command("validate",path,reject=label)
            (path/name).write_text(files[name],"utf8")
        (path/"hardware.toml").write_text(files["hardware.toml"].replace("PA7","PA6").replace("128","64"),"utf8")
        command("validate",path,reject="EXTI")
    result=build(path,files,("EDGE_PLAN",range(6),"EXTI route mismatch") if audit else None)
    if audit:
        result["mutations_rejected"]+=tamper(path,"PINS",[6,7,20,21],"pad table mismatch")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","g474_standard","f407_standard","h743_standard","f407_protected","h743_protected"],one,args.out,3)
