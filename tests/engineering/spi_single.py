"""Compile and replay SPI single-wire DMA in both directions. Never runs on a board."""
from pathlib import Path
import argparse
import json
import tomllib
from arm_fixture import build, command, device_source, need, policy, suite
import ioc_start

C = """#include "ss_driver.h"
#include "ss_config.h"

void Client_Run(void)
{
    SsBusRequest msg = { .tx_length=TXCOUNT, .rx_length=RXCOUNT, .data={0x55,0x12} };
    SsDriverPacket data;
    const SsId id = SS_DEVICE_SPI1;
    if (ss_driver_spi_start(id, 0, &msg, 12) == SS_OK &&
        ss_driver_bus_poll_try(id, msg.generation, &data) == SS_WOULD_BLOCK)
    {
        (void)ss_driver_bus_cancel(id, msg.generation);
    }
}
"""
RS = """#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn Client_Run() {
    let d=HANDLE_SPI1;
    if let Ok(key)=d.spi_exchange_start(0, &[0x55;TXCOUNT], 0, 12) {
        let _=d.bus_cancel(key);
    }
    RX
}
"""
IOC=ioc_start.SPI.replace("PB14.Signal=SPI2_MISO\n","").replace("DIRECTION_2LINES","DIRECTION_1LINE")+"""
Dma.Request0=SPI2_TX
Dma.SPI2_TX.0.Instance=DMA1_Stream4
Dma.SPI2_TX.0.Channel=DMA_CHANNEL_0
Dma.SPI2_TX.0.Direction=DMA_MEMORY_TO_PERIPH
"""
ioc_start.CASES["f407_ioc_p"]=("STM32F407VET6",IOC,"USART2,SPI2",[])


def fixture(key):
    board, mode, lang=key.split("_")
    multics=mode=="both"
    tx=mode!="rx"
    rx=mode!="tx"
    hw=device_source(board)
    pins={"PA4":"CS","PA5":"SCK","PA7":"MOSI"}
    opts="init=1,half_duplex=1,data_bits=16"
    if multics:
        pins["PB0"]="CS1"
        opts+=",cs1_data_bits=32,cs1_mode=2"
    rights=[]
    if tx:
        opts+=",dma_tx=1"
        rights.append("write")
    if rx:
        opts+=",dma_rx=1"
        rights.append("read")
    rights.append("dma")
    hw+="\n[pins]\n"+"".join(f'{pin}="SPI1_{role}"\n' for pin,role in pins.items())+f"""
[[devices]]
name="SPI1"
pins={json.dumps(list(pins))}
settings={{{opts}}}
"""
    grant=f'  {{device="SPI1",first=0,last={int(multics)},rights={json.dumps(rights)},exclusive=true}}'
    src="spi."+lang
    sys=policy("one_wire",src,grant,board!="f103").replace("stack_bytes = 16384","stack_bytes = 4096")
    rust_read="if let Ok(key)=d.spi_exchange_start(1,&[],8,12){let _=d.bus_cancel(key);}" if multics else ""
    code=(RS.replace("RX",rust_read) if lang=="rs" else C).replace("TXCOUNT",str(4*tx)).replace("RXCOUNT",str(4*rx))
    return {"hardware.toml":hw,"system.toml":sys,src:code}


def one(path,key):
    if "_ioc" in key:
        result=ioc_start.one(path,key,True)
        p=path/"移植 工作区"/"示例 1"
        hw=tomllib.loads((p/"hardware.toml").read_text("utf8"))
        settings=next(d["settings"] for d in hw["devices"] if d["name"]=="SPI2")
        grant=next(g for g in result["grants"] if g["device"]=="SPI2")
        need(settings["half_duplex"]==settings["dma_tx"]==1 and "dma_rx" not in settings
             and set(grant["rights"])=={"write","dma"},(settings,grant))
        return result
    files=fixture(key)
    first=key=="g474_tx_rs"
    if first:
        path.mkdir()
        for k,v in files.items():
            (path/k).write_text(v,"utf8")
        for k,old,new,err in (
            ("hardware.toml","dma_tx=1","dma_rx=1","TSIZE"),
            ("system.toml",'"write"','"read"',"DMA"),
            ("system.toml",'"write", "dma"','"write"',"DMA"),
            ("hardware.toml","data_bits=16","data_bits=16,event_irq=1","event_irq")
        ):
            need(old in files[k],old)
            (path/k).write_text(files[k].replace(old,new),"utf8")
            command("validate",path,reject=err)
            (path/k).write_text(files[k],"utf8")
    proof=("IP_ROUTES",[36],"native instance parameters mismatch") if first else None
    result=build(path,files,proof,record=first)
    stage=json.loads((path/".ss/build/image.json").read_bytes())["burst_staging"]
    row=stage["routes"][0]
    need(stage["bytes"]==(128 if "both" in key else 64) and
         bool(row[2])==("_rx" not in key) and bool(row[4])==("_tx" not in key),stage)
    result.update(staging=stage,negative=4 if first else 0)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--jobs",type=int,default=3)
    args=p.parse_args()
    suite(["f103_tx_c","g474_tx_rs","h743_rx_c","h743_both_rs","f407_ioc_p"],one,args.out,args.jobs)
