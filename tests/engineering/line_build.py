"""USART handshaking, DE, LIN and lifecycle on native ARM targets. No wire traffic."""
import argparse
import json
from pathlib import Path
from arm_fixture import build, command, device_source, need, policy, suite

CASES=("f103_standard","f407_standard","g474_standard","h743_standard",
       "f407_protected","g474_protected","h743_protected","h743_dma")

def fixture(key):
    board,mode=key.split("_")
    ports=[
        ("USART1","PA9 PA10", "lin=11, baud=19200"),
        ("USART3","PB10 PB11 PB14 PB13", "hw_flow=3, baud=38400"),
    ]
    if board in ("g474","h743"):
        ports.append(("USART2","PA2 PA3 PA1","rs485=2, de_assert=3, de_release=4, rx_irq=1"))
    else:
        ports.append(("USART2","PA2 PA3","tx_complete=1"))
    if mode=="dma":
        ports=[("USART2","PA2 PA3 PA1","rs485=1, de_assert=2, de_release=2, dma_tx=1, dma_rx=1, dma_circular=1")]
    grants=[]
    devices=[]
    pins={}
    for port,pads,config in ports:
        pads=pads.split()
        pins.update({pad:port+"_"+signal for pad,signal in zip(pads,("TX","RX","RTS","CTS"))})
        irq="irq=38\n" if "rx_irq" in config or mode=="dma" else ""
        devices.append(f'[[devices]]\nname="{port}"\npins={json.dumps(pads)}\n{irq}settings={{init=1, {config}}}\n')
        extra=',"dma"' if mode=="dma" else ""
        grants.append(f'    {{device="{port}", rights=["read","write"{extra}], exclusive=true}}')
    raw=device_source(board)+"\n[pins]\n"+"".join(f'{pin}="{name}"\n' for pin,name in pins.items())+"\n"+"\n".join(devices)
    file="serial.c"
    code="""#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    if (ss_driver_uart_tx_complete_try(SS_DEVICE_USART2) != SS_OK) { return; }
"""
    if mode!="dma":
        code+="""    if (ss_driver_uart_send_try(SS_DEVICE_USART3, 65u) != SS_OK) { return; }
    if (ss_driver_uart_lin_send_break_try(SS_DEVICE_USART1) != SS_OK) { return; }
    if (ss_driver_uart_lin_take_break_try(SS_DEVICE_USART1) != SS_OK) { return; }
"""
    code+="}\n"
    if board=="g474":
        file="serial.rs"
        code="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    if HANDLE_USART2.uart_tx_complete_try().is_err(){return}
    if HANDLE_USART1.lin_send_break_try().is_err(){return}
    let _ = HANDLE_USART1.lin_take_break_try();
}
"""
    system=policy("serial",file,",\n".join(grants),mode in ("protected","dma")).replace("stack_bytes = 16384","stack_bytes = 4096")
    return {"hardware.toml":raw,"system.toml":system,file:code}

def one(path,key):
    files=fixture(key)
    tests=[]
    if key=="g474_standard":
        tests=[("hardware.toml","de_assert=3","de_assert=32","RS485"),
               ("hardware.toml","rs485=2","rs485=1, hw_flow=1","RS485"),
               ("hardware.toml","lin=11","lin=12","lin=10"),
               ("hardware.toml","lin=11","lin=10, parity=2","lin=10"),
               ("hardware.toml","hw_flow=3","hw_flow=1","pin set"),
               ("system.toml","exclusive=true","exclusive=false","exclusive")]
    if tests:
        path.mkdir()
        for name,text in files.items():
            (path/name).write_text(text,"utf8")
        for name,base,replacement,reason in tests:
            need(base in files[name],base)
            (path/name).write_text(files[name].replace(base,replacement,1),"utf8")
            command("validate",path,reject=reason)
            (path/name).write_text(files[name],"utf8")
    table=None
    if key=="g474_standard":
        table=("IP_ROUTES",[n*40+i for n in range(3) for i in (20,24,28,32,36)],"native instance parameters mismatch")
    result=build(path,files,table,record=key=="h743_protected")
    result.update(negative=len(tests))
    return result

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(CASES,one,args.out,3)
