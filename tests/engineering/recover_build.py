"""Host-only ARM recovery entry and permission binding tests."""
import argparse
import json
from pathlib import Path

from arm_fixture import command, build, policy, device_source, suite
from bus_build import PADS
from event_build import CHIPS

C="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    for (;;)
    {
        uint32_t generation = 0u;
        if (ss_driver_i2c_recover_start(SS_DEVICE_I2C1, 100u, &generation) != SS_OK) { return; }
        if (ss_driver_bus_cancel(SS_DEVICE_I2C1, generation) != SS_OK) { return; }
        if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
    }
}
"""

RUST="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run() {
    let i = HANDLE_I2C1;
    loop {
        if i.i2c_recover_start(100).and_then(|g|i.bus_cancel(g)).is_err() { break }
        if ss::sleep(1).is_err() { break }
    }
}
"""


def fixture(board,protected):
    mux=board in ("g474","h743")
    name="I2C1"
    pins=[s.split(".")[0] for s in PADS[board][name][0].split()]
    roles="\n".join(f'{p}="{name}_{s}"' for p,s in zip(pins,["SCL","SDA"],strict=True))
    events="" if mux else f'irq={CHIPS[board]["instances"][name][-1]}\n'
    method="dma_tx=1,dma_rx=1" if mux else "event_irq=1"
    hw=device_source(board)+f"""
[pins]
{roles}

[[devices]]
name="{name}"
pins={json.dumps(pins)}
{events}settings={{init=1,speed_hz=100000,bus_clear=1,single_master=1,{method}}}
"""
    rights='"read","write","dma"' if mux else '"read","write"'
    grants=f"""    {{device="{name}",rights=["manage"],exclusive=true}},
    {{device="{name}",first=82,last=82,rights=[{rights}],exclusive=true}}"""
    src="clear.rs" if mux else "clear.c"
    sys=policy("recover",src,grants,protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    return {"hardware.toml":hw,"system.toml":sys,src:RUST if mux else C}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode=="protected")
    test=key=="g474_standard"
    if test:
        path.mkdir()
        for name,data in files.items():
            (path/name).write_text(data,"utf8")
        for name,old,value,error in [
            ("hardware.toml","single_master=1","single_master=0","single_master"),
            ("hardware.toml","bus_clear=1","bus_clear=2","bus_clear"),
            ("system.toml","tick_hz = 1000","tick_hz = 63","64..100000"),
            ("system.toml","exclusive=true","exclusive=false","manage grant"),
            ("system.toml",'    {device="I2C1",rights=["manage"],exclusive=true},',"","manage grant"),
        ]:
            file=path/name
            assert old in files[name]
            file.write_text(files[name].replace(old,value,1),"utf8")
            command("validate",path,reject=error)
            file.write_text(files[name],"utf8")
    check=("IP_ROUTES",range(36,40),"native instance parameters mismatch") if test else None
    return build(path,files,check,record=test)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","f407_standard","g474_standard","h743_standard",
           "g474_protected","h743_protected","f407_protected"],one,args.out,3)
