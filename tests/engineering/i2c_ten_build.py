"""Static 10-bit I2C namespaces, two addressing protocols, no probes."""
import argparse
from pathlib import Path
import tomllib
import ioc_start
from arm_fixture import build, command, device_source, need, policy, suite

C="""#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    SsBusRequest frame = {.tx_length=1u, .rx_length=2u, .data={0x11u}};
    if (ss_driver_i2c_start(SS_DEVICE_I2C1, 0x3ffu, &frame, 10u) == SS_OK) {
        (void)ss_driver_bus_cancel(SS_DEVICE_I2C1, frame.generation);
    }
}
"""
RS="""#![no_std]

#[no_mangle]
pub extern "C" fn Client_Run() {
    let d=ss::driver::Device(0);
    if let Ok(key)=d.i2c_start_at(0x355,&[1],2,10) {
        let _=d.bus_cancel(key);
    }
}
"""
IOC="""PB6.Signal=I2C1_SCL
PB7.Signal=I2C1_SDA
I2C1.AddressingMode=I2C_ADDRESSINGMODE_10BIT
I2C1.ClockSpeed=100000
"""
for key,part in (("ten_starter","STM32F103CBT6"),("ten_starter_p","STM32G474RET6")):
    ioc_start.CASES[key]=(part,IOC.replace("PB6","PB8").replace("PB7","PB9") if "G474" in part else IOC,"USART2,I2C1",["--endpoints","I2C1=0x355"])

def fixture(key):
    board,method,lang=key.split("_")
    dma=method=="dma"
    irq=method=="event"
    source="client."+lang
    extra=", dma_rx=1, dma_tx=1" if dma else ", event_irq=1" if irq else ""
    hw=device_source(board)+f"""
[pins]
PB6 = "I2C1_SCL"
PB7 = "I2C1_SDA"
[[devices]]
name="I2C1"
pins=["PB6","PB7"]
{"irq=31" if irq else ""}
settings={{init=1, address_bits=10{extra}}}
"""
    if board=="g474":
        hw=hw.replace("PB6","PB8").replace("PB7","PB9")
    grant='   {device="I2C1",first=853,last=1023,rights=["read","write"'+(',"dma"' if dma else '')+'],exclusive=true},'
    sy=policy("addr_ten",source,grant,board!="f103").replace("stack_bytes = 16384","stack_bytes = 4096")
    return {"hardware.toml":hw,"system.toml":sy,source:C if lang=="c" else RS}

def one(path,key):
    if key.startswith("ten_starter"):
        report=ioc_start.one(path,key,True)
        project=path/"移植 工作区"/"示例 1"
        dev=tomllib.loads((project/"hardware.toml").read_text("utf8"))["devices"]
        grant=tomllib.loads((project/"system.toml").read_text("utf8"))["apps"][0]["permissions"]
        need(any(g["device"]=="I2C1" and g["first"]==g["last"]==853 for g in grant),"IOC endpoint truncation")
        need(any(d["name"]=="I2C1" and d["settings"]["address_bits"]==10 for d in dev),"lost 10-bit selection")
        return report
    files=fixture(key)
    negative=0
    first=key=="f103_step_c"
    if key=="g474_event_c":
        path.mkdir()
        for name,data in files.items():
            (path/name).write_text(data.replace("PB8","PB6"),"utf8")
        command("validate",path,reject="pin/alternate")
        negative+=1
    if first:
        path.mkdir()
        for name,data in files.items():(path/name).write_text(data,"utf8")
        for name,old,new,reason in (
                ("hardware.toml","address_bits=10","address_bits=9","address_bits"),
                ("hardware.toml","address_bits=10","address_bits=7","0x08"),
                ("system.toml","last=1023","last=1024","0x3ff")):
            (path/name).write_text(files[name].replace(old,new),"utf8")
            command("validate",path,reject=reason)
            negative+=1
            (path/name).write_text(files[name],"utf8")
    proof=("IP_ROUTES",[39],"native instance parameters mismatch") if first else None
    result=build(path,files,proof,record=first)
    result.update(negative=negative)
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(["f103_step_c","ten_starter","f407_event_rs","g474_event_c","h743_dma_rs","ten_starter_p"],one,p.parse_args().out,3)
