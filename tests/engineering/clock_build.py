"""Offline static clock solver, manual preview, ELF and proof agreement."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tomllib

from arm_fixture import build, command, device_source, EXE, need, policy, suite

CLIENT="""#include "ss_kernel.h"

void Client_Run(void)
{
    for (;;)
    {
        if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
    }
}
"""
TARGETS={
    "f103":(72,["--hse-hz","8000000"]),
    "f407":(168,["--hse-hz","25000000","--vdd-min-mv","2700","--tolerance-ppm","25"]),
    "g474":(170,[]),
    "h743":(400,["--source","PLL_CSI","--ldo"]),
}


def preview(mcu,value,action="check",reject=False):
    p=subprocess.run([EXE,"clock",action,"--mcu",mcu,"--stdin","--json"],input=json.dumps(value).encode(),
                     capture_output=True,timeout=20)
    data=json.loads(p.stdout)
    if reject:
        need(p.returncode and not data["ok"],str(data)[:300])
        return None
    need(not p.returncode and data["ok"],str(data)[:300])
    return data["data"]


def config(board,protected,plan):
    source=device_source(board)
    hw=re.sub(r"(?m)^cpu_hz\s*=.*$","",source)+plan["toml"]
    files={"hardware.toml":hw,"system.toml":policy("clocked","client.c","",protected)
           .replace("stack_bytes = 16384","stack_bytes = 4096"),"client.c":CLIENT}
    return files


def one(path,key):
    board,mode=key.split("_")
    mcu=tomllib.loads(device_source(board))["mcu"]
    hz,params=TARGETS[board]
    solution=command("clock","solve","--mcu",mcu,"--cpu-hz",str(hz*1000000),*params)
    need(solution["cpu_hz"]==hz*1000000 and solution["board_evidence"]=="UNKNOWN","bad nominal rate")
    need(preview(mcu,solution["clock"])==solution,"solver/manual disagreement")
    preview(mcu,dict(solution["clock"],flash_wait_states=0),reject=True)
    files=config(board,mode=="protected",solution)
    test=mode=="standard"
    offsets=[0,8,12,16,len(solution["initialization"]["steps"])*20-4]
    check=("CLOCK_STEPS",offsets,"clock table differs") if test else None
    result=build(path,files,check,record=test)
    actual=command("platform",path)
    need(actual["clocks"]==solution["rates"] and actual["initialization"]==solution["initialization"],
         "project differs from preview")
    result.update(clock=solution["clock"],rates=solution["rates"],steps=len(solution["initialization"]["steps"]))
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    cases=[f"{k}_{mode}" for mode in ("standard","protected") for k in TARGETS if mode=="standard" or k!="f103"]
    suite(cases,one,args.out,3)
