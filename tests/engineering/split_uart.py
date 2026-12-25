"""One UART, two directions and a single DMA stream. No board access."""
import argparse
from pathlib import Path
import ioc_start
from arm_fixture import command,device_source,policy,build,need,suite,tamper

C="""#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    const SsId port = SS_DEVICE_USART2;
    SsBusRequest frame = {.tx_length=TXN, .rx_length=RXN, .data={0x11u}};
    uint32_t word = 0u;
    SsDriverPacket packet;
    if (ss_driver_uart_dma_start(port, 0u, &frame, 10u) == SS_OK) {
        PEER
        (void)ss_driver_bus_cancel(port,frame.generation);
    }
    (void)word;
    (void)packet;
}
"""
RS="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    let port=HANDLE_USART2;
    if let Ok(ticket)=port.uart_dma_start(&[0x11],0,10){
        let _=port.uart_read_try();
        let _=port.bus_cancel(ticket);
    }
}
"""
RING="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    let port=HANDLE_USART2;
    if let Ok(packet)=port.uart_read_try(){
        if let Some(&byte)=packet.bytes().first(){
            let _=port.send_byte(byte);
        }
    }
}
"""
ioc_start.CASES["f407_ring_p"]=("STM32F407VET6","\n".join(
    l for l in ioc_start.DMA.splitlines() if "USART2_TX" not in l)+"\n","USART2",[])

def files(key):
    family,method,lang=key.split("_")
    desc={
       "tx":"dma_tx=1",
       "rx":"dma_rx=1, idle=1",
       "irq":"dma_tx=1, rx_irq=1, idle=1",
       "ring":"dma_rx=1, dma_circular=1, idle=1",
    }[method]
    hw=device_source(family)+f"""
[pins]
PA2="USART2_TX"
PA3="USART2_RX"
[[devices]]
name="USART2"
pins=["PA2","PA3"]
irq=38
settings={{init=1,baud=57600,{desc}}}
"""
    source="client."+lang
    grants='    {device="USART2",rights=["read","write","dma"],exclusive=true},'
    sys=policy("split",source,grants,family!="f103").replace("stack_bytes = 16384","stack_bytes = 4096")
    if lang=="rs":
        app=RING if method=="ring" else RS
    else:
        tx=method in ("irq","tx")
        peer={"tx":"receive_try(port,&word)","rx":"send_try(port,0x34u)","irq":"read_try(port,&packet)"}[method]
        app=C.replace("PEER","(void)ss_driver_uart_"+peer+";").replace("TXN","1u" if tx else "0u").replace("RXN","0u" if tx else "8u")
    return {"hardware.toml":hw,"system.toml":sys,source:app}

def one(path,key):
    if key.endswith("_p"):
        rr=ioc_start.one(path,key,True)
        need(set(rr["grants"][0]["rights"])=={"read","write","dma"},"wrong grants")
        return rr
    fixture=files(key)
    path.mkdir()
    for name,body in fixture.items():
        (path/name).write_text(body,"utf8")
    command("validate",path)
    failures=0
    if key=="g474_irq_rs":
        for file,before,after,why in [
            ("hardware","dma_tx=1","dma_tx=1,dma_rx=1","single receiver"),
            ("hardware","dma_tx=1","dma_tx=1,dma_rx_slot=1","matching slots"),
            ("system",',"dma"',"","DMA"),
            ("system","exclusive=true","exclusive=false","exclusive"),
        ]:
            name=file+".toml"
            (path/name).write_text(fixture[name].replace(before,after),"utf8")
            command("validate",path,reject=why)
            failures+=1
            (path/name).write_text(fixture[name],"utf8")
    table=("BURST_PLAN",[2,3,4,5,6,7],"DMA owner, slot, request or staging mismatch")
    result=build(path,fixture,table)
    result["mutations_rejected"]+=tamper(path,"IP_ROUTES",[39],"native instance parameters mismatch")
    result["rejects"]=failures
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(["f407_ring_p","g474_irq_rs","h743_rx_c","f103_tx_c","g474_ring_rs"],one,p.parse_args().out,3)
