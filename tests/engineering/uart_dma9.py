"""Native 9-bit UART finite and circular DMA. No board needed."""
import argparse
from pathlib import Path
import json
import tomllib

import ioc_start
from arm_fixture import build, command, need, suite
from ring_build import fixture as serial

C = """#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    const SsId port=SS_DEVICE_USART2;
    SsBusRequest request={.tx_length=4, .rx_length=RXCOUNT, .data={0x11,1,0xff,0}};
    SsDriverPacket packet;
    if (ss_driver_uart_dma_start(port,0,&request,20) == SS_OK &&
        ss_driver_bus_poll_try(port,request.generation,&packet) == SS_WOULD_BLOCK)
    {
        (void)ss_driver_bus_cancel(port,request.generation);
    }
    READ
}
"""
RS = """#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn Client_Run(){
    let uart=HANDLE_USART2;
    if let Ok(key)=uart.uart_dma_start(&[0xff,1,0x44,0],RXCOUNT,10) {
        if uart.bus_poll_try(key).is_err() {let _=uart.bus_cancel(key);}
    }
    READ
}
"""

IOC=ioc_start.DMA+"""USART2.WordLength=UART_WORDLENGTH_9B
USART2.Parity=UART_PARITY_NONE
Dma.USART2_RX.0.MemDataAlignment=DMA_MDATAALIGN_HALFWORD
Dma.USART2_RX.0.PeriphDataAlignment=DMA_PDATAALIGN_HALFWORD
Dma.USART2_TX.1.MemDataAlignment=DMA_MDATAALIGN_HALFWORD
Dma.USART2_TX.1.PeriphDataAlignment=DMA_PDATAALIGN_HALFWORD
"""
ioc_start.CASES["f407_9ioc_p"]=("STM32F407VET6",IOC,"USART2",[])


def one(path,key):
    if key=="f407_9ioc_p":
        result=ioc_start.one(path,key,True)
        p=path/"移植 工作区"/"示例 1"
        dev=tomllib.loads((p/"hardware.toml").read_text("utf8"))["devices"]
        cfg=next(d["settings"] for d in dev if d["name"]=="USART2")
        need(cfg["data_bits"]==9 and cfg["dma_circular"]==cfg["dma_tx"]==cfg["dma_rx"]==1,cfg)
        return result
    family,mode,lang=key.split("_")
    protected=family!="f103"
    ring=mode=="ring"
    src="client."+lang
    files=serial(family,"protected" if protected else "standard")
    old="client.rs" if protected else "client.c"
    del files[old]
    files["system.toml"]=files["system.toml"].replace(old,src)
    settings="data_bits=9,idle=1"+(",dma_circular=1" if ring else "")
    files["hardware.toml"]=files["hardware.toml"].replace("dma_circular=1",settings,1)
    read=("let _=uart.uart_receive_word(); let _=uart.uart_read_try();" if lang=="rs" else
          "uint32_t data; (void)ss_driver_uart_receive_try(port,&data); (void)ss_driver_uart_read_try(port,&packet);")
    files[src]=(C if lang=="c" else RS).replace("RXCOUNT","0" if ring else "32").replace("READ",read if ring else "")
    test=key=="g474_ring_c"
    if test:
        path.mkdir()
        for k,v in files.items():
            (path/k).write_text(v,"utf8")
        for invalid,err in [
            ("data_bits=9,parity=1","parity"),
            ("data_bits=9,rx_irq=1","UART"),
            ("data_bits=9,dma_rx_slot=20","DMA"),
        ]:
            (path/"hardware.toml").write_text(files["hardware.toml"].replace("data_bits=9",invalid),"utf8")
            command("validate",path,reject=err)
    proof=("IP_ROUTES",[36,37],"native instance parameters mismatch")
    result=build(path,files,proof if test else None,record=test)
    stage=json.loads((path/".ss/build/image.json").read_bytes())["burst_staging"]
    need(stage["bytes"]==(256 if protected else 128),stage)
    result.update(receive=mode,payload_bits=9,buffer_bytes=stage["bytes"],negative=3 if test else 0)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--jobs",type=int,default=3)
    args=p.parse_args()
    suite(["f103_ring_c","f407_9ioc_p","g474_ring_c","h743_ring_rs","f407_fixed_rs"],one,args.out,args.jobs)
