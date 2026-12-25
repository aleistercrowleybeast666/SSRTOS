"""Single-ended static scan sequences, mixed DMA and stepped acquisition, no physical I/O."""
from pathlib import Path
import argparse
import json
import tomllib

from arm_fixture import ROOT,build,command,device_source,policy,suite

PADS=tomllib.loads((ROOT/"platform/stm32/pads.toml").read_text("utf8"))
PROFILES={
 "f103":[[0,1,17],[2,3]],
 "f407":[[14,15,17],[7,6],[0,1]],
 "g474":[[1,2,18],[3,4],[1],[4],[2,1]],
 "h743":[[16,17],[18,19],[5,9,19]],
}

C="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    for (;;)
    {
        uint32_t generation;
        SsDriverPacket packet;
        if (ss_driver_adc_scan_start(SS_DEVICE_ADC1, 25u, &generation) != SS_OK) { return; }
        if (ss_driver_timer_run(SS_DEVICE_TIM3, 1u) != SS_OK) { return; }
        SsResult result;
        do
        {
            if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
            result = ss_driver_bus_poll_try(SS_DEVICE_ADC1, generation, &packet);
        } while (result == SS_WOULD_BLOCK);
        if (result != SS_OK || packet.length != 6u) { return; }
    }
}
"""
RUST="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run() {
    let sensor=HANDLE_PRIMARY;
    let trigger=HANDLE_TIM3;
    loop {
        let Ok(ticket)=sensor.adc_scan_start(25) else {return};
        if trigger.timer_run(true).is_err() || ss::sleep(3).is_err() {return}
        if sensor.bus_poll_try(ticket).is_err() {
            let _=sensor.bus_cancel(ticket);
        }
    }
}
"""


def fixture(board,protected):
    grants=['    {device="TIM3",rights=["manage"],exclusive=true}']
    lines=['[[devices]]\nname="TIM3"\nsettings={init=1,one_pulse=1,trgo=1,period_us=1000}\n']
    signals=[]
    primary=3 if board=="h743" else 1
    for i,channels in enumerate(PROFILES[board],1):
        key=f"ADC{i}"
        pads=PADS[board][key][0].split()
        selected=[]
        dma=i!=2 or board=="f407"
        opts="dma_rx=1," if dma else ""
        if i==primary:
            opts+="trigger_tim=3,vrefint=1,"
        for ch in channels:
            if i!=primary or ch!=channels[-1]:
                opts+=f"sample_ch{ch}={ch%8},"
                selected.append(pads[ch])
                prefix="INP" if board=="h743" else "IN"
                signals.append(f'{pads[ch]}="{key}_{prefix}{ch}"')
            extra=',"dma"' if dma else ''
            grants.append(f'    {{device="{key}",first={ch},last={ch},rights=["read"{extra}],exclusive=true}}')
        lines.append(f'[[devices]]\nname="{key}"\npins={json.dumps(selected)}\n'
                     f'settings={{init=1,scan=1,{opts}sample_code=6,resolution=12}}\n')
    src="scan.rs" if board in ("g474","h743") else "scan.c"
    sys=policy("converters",src,",\n".join(grants),protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    hw=device_source(board)+"\n[pins]\n"+"\n".join(signals)+"\n\n"+"\n".join(lines)
    return {"system.toml":sys,"hardware.toml":hw,src:C if src.endswith(".c") else RUST.replace("PRIMARY",f"ADC{primary}")}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode=="protected")
    test=key=="g474_standard"
    if test:
        path.mkdir()
        for name,body in files.items():
            (path/name).write_text(body,"utf8")
        for name,old,new,label in [
            ("hardware.toml","trgo=1","trgo=0","one_pulse"),
            ("hardware.toml","sample_code=6","sample_code=8","ADC clock"),
            ("hardware.toml","sample_code=6","sample_code=6,sample_ch18=5","external ADC"),
            ("hardware.toml","resolution=12","resolution=16","ADC clock"),
            ("hardware.toml","trigger_tim=3","trigger_tim=5","trigger_tim"),
            ("hardware.toml","dma_rx=1,","","TRGO"),
            ("system.toml","first=18,last=18","first=19,last=19","all configured ranks"),
            ("system.toml",',"dma"',"","DMA"),
        ]:
            file=path/name
            file.write_text(files[name].replace(old,new,1),"utf8")
            command("validate",path,reject=label)
            file.write_text(files[name],"utf8")
    check=("IP_ROUTES",[56,60,64,65,68,75,76,78],"native instance parameters mismatch") if test else None
    report=build(path,files,check,record=test)
    report["ranks"]=PROFILES[board]
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["g474_standard","f103_standard","f407_standard","h743_standard","f407_protected",
           "g474_protected","h743_protected"],one,args.out,3)
