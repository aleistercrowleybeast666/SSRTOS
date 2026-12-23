"""Verify routed DMA on each reviewed family, never a hardware run."""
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
    for (;;)
    {
        SsBusRequest request = {.tx_length = 4u, .rx_length = 4u};
        if (ss_driver_uart_dma_start(SS_DEVICE_USART2, 0u, &request, 20u) != SS_OK) { return; }
        if (ss_driver_bus_cancel(SS_DEVICE_USART2, request.generation) != SS_OK) { return; }
        if (ss_driver_spi_start(SS_DEVICE_SPI1, 0u, &request, 20u) != SS_OK) { return; }
        if (ss_driver_bus_cancel(SS_DEVICE_SPI1, request.generation) != SS_OK) { return; }
        if (ss_kernel_time_sleep(2u) != SS_OK) { return; }
    }
}
"""
RS="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    loop {
        let u=HANDLE_USART2;
        let s=HANDLE_SPI1;
        let i=HANDLE_I2C1;
        if u.uart_dma_start(&[0x55], 16, 20).and_then(|g|u.bus_cancel(g)).is_err(){break}
        if s.spi_start(0, &[0;4], 20).and_then(|g|s.bus_cancel(g)).is_err(){break}
        if i.i2c_start(0x52, &[0], 4, 20).and_then(|g|i.bus_cancel(g)).is_err(){break}
        if ss::sleep(1).is_err(){break}
    }
}
"""


def fixture(board,protected):
    mux=board in ("g474","h743")
    pads,lines,grants=[],[],[]
    def use(name,roles,config,interval=""):
        pins=[p.split(".")[0] for p in PADS[board][name][0].split()]
        pads.extend(f'{p}="{name}_{role}"' for p,role in zip(pins,roles,strict=True))
        lines.append(f'[[devices]]\nname="{name}"\npins={json.dumps(pins)}\n'
                     f'settings={{init=1,dma_tx=1,dma_rx=1,{config}}}\n')
        grants.append(f'    {{device="{name}",{interval}rights=["read","write","dma"],exclusive=true}}')
    use("USART2",["TX","RX"],"baud=115200,idle=1,dma_tx_slot=7")
    use("SPI1",["CS","SCK","MISO","MOSI"],"data_bits=16,mode=3")
    if mux:
        use("I2C1",["SCL","SDA"],"dma_rx_slot=11,speed_hz=100000","first=82,last=82,")
    src="stream.rs" if mux else "stream.c"
    sys=policy("serial_dma",src,",\n".join(grants),protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    hw=device_source(board)+"\n[pins]\n"+"\n".join(pads)+"\n\n"+"\n".join(lines)
    return {"system.toml":sys,"hardware.toml":hw,src:RS if mux else C}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode=="protected")
    test=key=="g474_standard"
    if test:
        path.mkdir()
        for name,value in files.items():
            (path/name).write_text(value,"utf8")
        for name,old,new,label in [
            ("hardware.toml","dma_rx_slot=11","dma_rx_slot=7","no available DMA"),
            ("hardware.toml","dma_tx_slot=7","dma_tx_slot=17","DMA burst"),
            ("hardware.toml","idle=1","rx_irq=1","IRQ"),
            ("hardware.toml","dma_tx=1","dma_tx=0","DMA"),
            ("system.toml",',"dma"',"","DMA"),
            ("system.toml","exclusive=true","exclusive=false","DMA"),
            ("system.toml",'"read",',"","DMA"),
        ]:
            file=path/name
            file.write_text(files[name].replace(old,new,1),"utf8")
            command("validate",path,reject=label)
            file.write_text(files[name],"utf8")
    check=("BURST_PLAN",range(8),"DMA owner, slot, request or staging mismatch") if test else None
    return build(path,files,check,record=test)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","g474_standard","f407_standard","h743_standard",
           "f407_protected","g474_protected","h743_protected"],one,args.out,3)
