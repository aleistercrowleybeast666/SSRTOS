"""Independent serial RX rings, link tables and per-instance policy, cross-compile only."""
import argparse
import json
from pathlib import Path
import tomllib
import sys

from arm_fixture import ROOT, build, command, device_source, policy, suite, tamper, need

SOURCE="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    const SsId ports[] = { INPUTS };
    for (;;)
    {
        for (uint32_t i = 0u; i < (sizeof(ports) / sizeof(ports[0])); ++i)
        {
            SsDriverPacket data;
            const SsResult status = ss_driver_uart_read_try(ports[i], &data);
            if (status != SS_OK && status != SS_WOULD_BLOCK) { return; }
        }
        if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
    }
}
"""
PADS=tomllib.loads((ROOT/"platform/stm32/pads.toml").read_text("utf8"))
sys.path.insert(0,str(ROOT/"tools/stm32"))
import silicon
HW=silicon.load()
GROUPS={"f103":["USART1","USART2","USART3"], "f407":["USART1","USART2","USART3","UART4","UART5","USART6"],
        "g474":["USART1","USART2","USART3","UART4","UART5"],
        "h743":["USART1","USART2","USART3","UART4","UART5","USART6","UART7","UART8"]}


def device(board,key):
    pads=PADS[board][key][0].split()
    pads=[item.split(".")[0] for item in pads]
    irq=HW[board]["instances"][key][-1]
    config="rx_irq=1, baud=115200"
    if key!="USART2":
        config+=", data_bits=8, parity=1, stop_bits=2, idle=1"
    return ([f'{pad}="{key}_{signal}"' for pad,signal in zip(pads,["TX","RX"],strict=True)],
            f'[[devices]]\nname="{key}"\npins={json.dumps(pads)}\nirq={irq}\nsettings={{init=1, {config}}}\n')


def fixture(board,protected):
    members=GROUPS[board]
    grants=",\n".join(f'    {{device="{key}",rights=["read","write"],exclusive=true}}' for key in members)
    sys=policy("multi_uart","reader.c",grants,protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    pads,parts=[],[]
    for key in members:
        signals,desc=device(board,key)
        pads.extend(signals)
        parts.append(desc)
    hw=device_source(board)+"\n[pins]\n"+"\n".join(pads)+"\n\n"+"\n".join(parts)
    return {"system.toml":sys,"hardware.toml":hw,
            "reader.c":SOURCE.replace("INPUTS",", ".join("SS_DEVICE_"+k for k in members))}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode=="protected")
    test=key=="g474_standard"
    if test:
        path.mkdir()
        for name,data in files.items():
            (path/name).write_text(data,"utf8")
        for old,value,label in [("irq=39","irq=37","IRQ"),("data_bits=8","data_bits=9","UART"),
                                ("idle=1","idle=2","UART"),("rx_irq=1","rx_irq=0","IDLE")]:
            (path/"hardware.toml").write_text(files["hardware.toml"].replace(old,value,1),"utf8")
            command("validate",path,reject=label)
    result=build(path,files)
    result["receivers"]=GROUPS[board]
    if test:
        result["mutations_rejected"]=sum(tamper(path,*args) for args in [
            ("IP_ROUTES",[0,4,8,12,13,14,15],"native instance route mismatch"),
            ("IP_ROUTES",range(16,40,4),"native instance parameters mismatch"),
            ("RX_IDS",[0,2,4,6,8],"UART receiver index mismatch")])
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","f407_standard","g474_standard","h743_standard","g474_protected","h743_protected"],one,args.out,3)
