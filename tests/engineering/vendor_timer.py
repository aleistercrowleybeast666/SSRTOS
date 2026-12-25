"""Two vendor timer backends on controllers without a native declaration. No Cube sources leave the lab."""
import argparse
import json
from pathlib import Path
import sys
import tomllib
from arm_fixture import ROOT, build, command, need, suite, tamper
from vendor_build import CONFIGS

sys.path.insert(0, str(ROOT/"tools/stm32"))
from cmsis import Header

APP="""#include "ss_kernel.h"
#include "@SERIES@_hal.h"
#include "@SERIES@_ll_tim.h"

void Blink_Run(void)
{
    TIM_HandleTypeDef timer = {0};
    timer.Instance = TIM7;
    timer.Init.Prescaler = 799u;
    timer.Init.CounterMode = TIM_COUNTERMODE_UP;
    timer.Init.Period = 999u;
    if (HAL_TIM_Base_Init(&timer) != HAL_OK || HAL_TIM_Base_Start(&timer) != HAL_OK) { return; }
    LL_TIM_SetAutoReload(TIM6, 65535u);
    LL_TIM_EnableCounter(TIM6);
    for (;;)
    {
        if (ss_kernel_time_sleep(5u) != SS_OK) { return; }
        LL_TIM_SetAutoReload(TIM6, 32768u + __HAL_TIM_GET_COUNTER(&timer));
    }
}
"""


def one(path, key, parts):
    mcu=CONFIGS[key]
    command("new",path,"minimal","--mcu",mcu)
    args=("vendor",path,"--owner","blink")
    command(*args,"--select","TIM5=HAL",reject="SS223")
    command(*args,"--select","TIM7=HAL,TIM7=LL",reject="SS223")
    data=parts["F407" if key=="f405" else key.upper()]
    options=("--hal",data["hal"],"--header",data["cmsis"],"--core",data["core"])
    if key=="h743":
        options=("--pack",Path(data["hal"]).parents[2])
    request=(*args,"--select","TIM6=LL,TIM7=HAL",*options)
    proposal=command(*request)
    command(*request,"--apply","--review",proposal["review"])
    sysfile=path/"system.toml"
    sysfile.write_text(sysfile.read_text("utf8").replace("stack_bytes = 768","stack_bytes = 2048"),"utf8")
    report=build(path,{"blink.c":APP.replace("@SERIES@",mcu[:7].lower()+"xx")},
                 ("CLOCK_STEPS",[0,24],"clock table differs"))
    report["mutations_rejected"]+=tamper(path,"CLOCK_CHECKS",[4,20],"clock table differs")
    command("verify",path)
    report.update(timers={"TIM6":"LL","TIM7":"HAL"},reserved_timer_rejected=True,
                  duplicate_rejected=True,snapshot=proposal["snapshot"]["sha256"])
    return report


def checked(path,key,parts):
    report=one(path,key,parts)
    driver="f407" if key=="f405" else key
    src=Path(parts[driver.upper()]["header"])
    if key=="f405":
        src=src.with_name("stm32f405xx.h")
    header=Header(src)
    gates=tomllib.loads((ROOT/"platform/stm32/vendor.toml").read_text("utf8"))[driver]
    for name,(reg,bit,bus) in gates.items():
        row=header.rcc[name]["enable"]
        need(len(row)==1 and row[0]["address"]==reg and row[0]["bit"]==bit and
             row[0]["register"].startswith("APB"+str(bus)),(key,name,row))
    report.update(device_header=header.facts["sha256"],gate_checks=len(gates))
    return report


if __name__=="__main__":
    cases=["f405","f407","g474","h743"]
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--local",type=Path,required=True)
    parser.add_argument("--part",choices=cases)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--jobs",type=int,default=2)
    args=parser.parse_args()
    inputs=json.loads(args.local.read_bytes())["parts"]
    suite([args.part] if args.part else cases,lambda path,key:checked(path,key,inputs),args.out,args.jobs)
