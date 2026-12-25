"""Asynchronous UART controls. No physical traffic or SWD."""
import argparse
from pathlib import Path
import json
import ioc_start
import line_build
from arm_fixture import build,command,need,suite

ONE="USART2.OneBitSampling=UART_ONE_BIT_SAMPLE_ENABLE\n"
FLAGS="""USART2.SwapParam=ADVFEATURE_SWAP_ENABLE
USART2.RxPinLevelInvert=UART_ADVFEATURE_RXINV_ENABLE
USART2.TxPinLevelInvertParam=ADVFEATURE_TXINV_ENABLE
USART2.MSBFirst=UART_ADVFEATURE_MSBFIRST_ENABLE
USART2.DataInvertParam=ADVFEATURE_DATAINV_ENABLE
"""
PADS={"c031":"C031C6","c071":"C071RB","g071":"G071RB","f407_p":"F407VE","g474_p":"G474RE","h743_p":"H743ZI"}
for key,part in PADS.items():
    body=ONE+("" if part.startswith("F") else FLAGS)
    ioc_start.CASES[key]=("STM32"+part+"T6",body,"USART2",["--ldo"] if part.startswith("H") else [])

def one(path,key,inputs):
    if key in PADS:
        result=ioc_start.one(path,key,True)
        return result
    if key=="h743_dma":
        files=line_build.fixture(key)
        text=files["hardware.toml"].replace("rs485=1","rs485=1,swap=1,msb_first=1,data_invert=1,one_bit=1")
        files["hardware.toml"]=text
        tests=[("swap=1","swap=2","swap"),("swap=1","tx_invert=3","tx_invert"),("one_bit=1","one_bit=2","one_bit")]
        path.mkdir()
        for name,body in files.items():
            (path/name).write_text(body,"utf8")
        for a,b,c in tests:
            (path/"hardware.toml").write_text(text.replace(a,b),"utf8")
            command("validate",path,reject=c)
        r=build(path,files,("IP_ROUTES",[24,25,26,28,29],"native instance parameters mismatch"),record=True)
        r["negative"]=len(tests)
        return r
    family,style=key.split("_")
    arm=family.upper()
    tx=style=="tx"
    vendor=style in ("HAL","LL")
    use=("--ldo",) if family=="h743" else ()
    part="STM32"+PADS[family+"_p"]+"T6"
    body=ioc_start.UART+FLAGS+ONE
    if not vendor:
        body="USART2.Swap=UART_ADVFEATURE_SWAP_ENABLE\n"+("PA3.Signal=USART2_RX\nUSART2.Mode=UART_MODE_TX\n" if tx else "PA2.Signal=USART2_TX\nUSART2.Mode=UART_MODE_RX\n")
    source=path.with_suffix(".ioc")
    source.write_text("Mcu.CPN="+part+"\n"+body,"utf8")
    args=("new",path,"minimal" if vendor else "protected_app","--enable","USART2","--ioc",source,*use)
    review=command(*args,"--preview")
    command(*args,"--review",review["review"])
    if not vendor:
        hw=path/"hardware.toml"
        good=hw.read_text("utf8")
        other=good.replace("PA3","PA2").replace("USART2_RX","USART2_TX") if tx else good.replace("PA2","PA3").replace("USART2_TX","USART2_RX")
        need(other!=good,"missing swapped pad")
        hw.write_text(other,"utf8")
        command("validate",path,reject="pin set")
        hw.write_text(good,"utf8")
        result=build(path,{},("IP_ROUTES",[25,26],"native instance parameters mismatch"))
        result["negative"]=1
        return result
    src=inputs[arm]
    args=("vendor",path,"--owner","blink","--select","USART2="+style,"--transfer",
          "--hal",src["hal"],"--header",src["cmsis"],"--core",src["core"])
    rev=command(*args)
    command(*args,"--apply","--review",rev["review"])
    result=build(path,{})
    dep=json.loads((path/".ss/build/evidence.json").read_bytes())["dependencies"]["blink"]
    header="_ll_usart.h" if style=="LL" else "_hal_uart.h"
    need(any(i.endswith(header) for i in dep) and any(i.endswith("ss_vendor_bridge.c") for i in dep),header)
    result["pack"]=rev["snapshot"]["sha256"]
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--local",type=Path)
    p.add_argument("--case",action="append")
    args=p.parse_args()
    inputs=json.loads(args.local.read_bytes())["parts"] if args.local else {}
    cases=list(PADS)+["g474_rx","h743_tx","h743_dma"]
    if inputs:
        cases+=["h743_HAL","g474_LL"]
    suite(args.case or cases,lambda path,key:one(path,key,inputs),args.out,3)
