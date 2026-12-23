"""Cross-check TIM1/2/3/4/8 channels, authority and retained descriptors. No physical I/O."""
import argparse
import json
from pathlib import Path
import tomllib
from arm_fixture import ROOT, build, command, device_source, policy, suite

PADS=tomllib.loads((ROOT/"platform/stm32/pads.toml").read_text("utf8"))
C="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    uint32_t sample;
    if (ss_driver_pwm_write(SS_DEVICE_TIM3, 2u, 50u) != SS_OK) { return; }
    if (ss_driver_timer_run(SS_DEVICE_TIM3, 1u) != SS_OK) { return; }
    for (;;)
    {
        const SsResult result = ss_driver_timer_capture_try(SS_DEVICE_TIM3, 3u, &sample);
        if (result == SS_OK)
        {
            if (ss_driver_pwm_write(SS_DEVICE_TIM3, 4u, sample % 1000u) != SS_OK) { return; }
        }
        else if (result != SS_WOULD_BLOCK && result != SS_OVERFLOW) { return; }
        if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
    }
}
"""
RUST="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    let t=HANDLE_TIM3;
    if t.pwm(1,50).is_err() || t.timer_run(true).is_err(){return}
    for _ in 0..100 {
        if let Ok(sample)=t.timer_capture_try(3){
            if t.pwm(4,sample%1000).is_err(){break}
        }
        if ss::sleep(1).is_err(){break}
    }
    let _=t.timer_reset();
}
"""


def fixture(board,protected):
    lines,pads,grants=[],[],[]
    def use(key,roles,config,permissions):
        declared=[]
        for pin,role in roles:
            declared.append(pin)
            pads.append(f'{pin}="{key}_CH{role}"')
        lines.append(f'[[devices]]\nname="{key}"\npins={json.dumps(declared)}\nsettings={{init=1,{config}}}\n')
        grants.append(f'    {{device="{key}",rights=["read","manage","reset"],exclusive=true}}')
        for first,last,right in permissions:
            grants.append(f'    {{device="{key}",first={first},last={last},rights=["{right}"],exclusive=true}}')
    use("TIM1",[("PA8","1"),("PB13","1N")],"pwm=1,complementary=1,deadtime_ticks=32",[(1,1,"write")])
    use("TIM2",[("PA0","1"),("PA1","2")],"encoder=1,period_counts=65536,input_filter=3",[])
    use("TIM3",[("PA6","1"),("PA7","2"),("PB0","3"),("PB1","4")],
        "pwm=3,capture=4,compare=8,falling=4,period_us=1000",[(1,2,"write"),(3,3,"read"),(4,4,"write")])
    use("TIM4",[("PB6","1")],"one_pulse=1,pwm=1",[(1,1,"write")])
    if "TIM8" in PADS[board]:
        use("TIM8",[("PC6","1")],"capture=1",[(1,1,"read")])
    code="timers.rs" if board in ("g474","h743") else "timers.c"
    sys=policy("multi_timer",code,",\n".join(grants),protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    hw=device_source(board)+"\n[pins]\n"+"\n".join(pads)+"\n\n"+"\n".join(lines)
    return {"system.toml":sys,"hardware.toml":hw,code:C if code.endswith(".c") else RUST}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode=="protected")
    test=key=="f407_standard"
    if test:
        path.mkdir()
        for name,body in files.items():
            (path/name).write_text(body,"utf8")
        for name,old,new,label in [
            ("system.toml","first=1,last=2","first=1,last=3","timer endpoint"),
            ("system.toml",'"read","manage","reset"','"read","reset"',"exclusive owner"),
            ("system.toml",'"manage","reset"','"configure","manage"',"static"),
            ("hardware.toml","deadtime_ticks=32","deadtime_ticks=128","deadtime"),
            ("hardware.toml","capture=4","capture=5","disjoint"),
            ("hardware.toml","one_pulse=1,pwm=1","one_pulse=1,capture=1","one_pulse"),
            ("hardware.toml","PB6","PA5","alternate-function")]:
            (path/name).write_text(files[name].replace(old,new),"utf8")
            command("validate",path,reject=label)
            (path/name).write_text(files[name],"utf8")
    return build(path,files,("IP_ROUTES",range(16,40,4),"native instance parameters mismatch") if test else None,
                 record=key=="h743_protected")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","f407_standard","g474_standard","h743_standard","f407_protected","g474_protected","h743_protected"],one,args.out,3)
