"""One SPI owner, up to eight individually granted software chip selects."""
import argparse
from pathlib import Path
import json
from arm_fixture import build, command, device_source, policy, suite

C = """#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    for (uint32_t cs=0u; cs < NUM_TARGETS; ++cs) {
        SsBusRequest frame = {.tx_length = 4u, .rx_length = 4u};
        if (ss_driver_spi_start(SS_DEVICE_SPI1, cs, &frame, 20u) != SS_OK) { return; }
        if (ss_driver_bus_cancel(SS_DEVICE_SPI1, frame.generation) != SS_OK) { return; }
    }
}
"""
RS="""#![no_std]

#[no_mangle]
pub extern "C" fn Client_Run() {
    let d=ss::driver::Device(0);
    for cs in 0..NUM_TARGETS {
        if let Ok(generation)=d.spi_start(cs, &[0;4],20){
            let _=d.bus_cancel(generation);
        }
    }
}
"""

def fixture(key):
    family,mode,language=key.split("_")
    irq=mode=="irq"
    dma=mode=="dma"
    locked=family!="f103" and mode!="step"
    slots=8 if family=="f407" else 3
    pads=["PB0","PB1","PA4","PC0","PC1","PC2","PC3","PB2"][:slots]
    signals={"PA5":"SCK","PA6":"MISO","PA7":"MOSI"}
    for i,pad in reversed(list(enumerate(pads))):
        signals[pad]=f"CS{i or ''}"
    extra=",event_irq=1" if irq else ",dma_rx=1,dma_tx=1" if dma else ""
    pins="\n".join(f'{pin}="SPI1_{signal}"' for pin,signal in signals.items())
    frequency=32 if family=="h743" else 16
    hw=device_source(family)+f"""
[pins]
{pins}
[[devices]]
name="SPI1"
pins={json.dumps(list(signals))}
{"irq=35" if irq else ""}
settings={{init=1,mode=0,divider=16,cs1_mode=3,cs1_divider=64,cs1_data_bits={frequency},cs2_lsb_first=1{extra}}}
"""
    src="client."+language
    rights='"read","write"' + (',"dma"' if dma else '')
    grants=f'   {{device="SPI1",first=0,last={slots-1},rights=[{rights}],exclusive=true}},'
    sy=policy("multics",src,grants,locked).replace("stack_bytes = 16384","stack_bytes = 4096")
    return {"hardware.toml":hw,"system.toml":sy,src:(C if language=="c" else RS).replace("NUM_TARGETS",str(slots))},slots

def one(path,key):
    files,num=fixture(key)
    negatives=[]
    special=key=="g474_step_c"
    if special:
        path.mkdir()
        for name,data in files.items():
            (path/name).write_text(data,"utf8")
        for old,new,why in [
            ("SPI1_CS2","SPI1_CS4","missing its pin set"),
            ("SPI1_CS2","SPI1_CS1","missing its pin set"),
            ("SPI1_CS2","SPI1_CS8","pin/alternate"),
            ("cs2_lsb_first","cs3_lsb_first","missing chip select"),
            ("cs1_divider=64","cs1_divider=12","power-of-two"),
            ("cs1_mode=3","cs1_mode=4","SPI requires"),
            ("cs1_data_bits=16","cs1_data_bits=17","frame width"),
            ("init=1","init=1,hw_cs=1","pin/alternate"),
            ("last=2","last=3","chip-select"),
        ]:
            name="hardware.toml" if old in files["hardware.toml"] else "system.toml"
            assert old in files[name]
            (path/name).write_text(files[name].replace(old,new,1),"utf8")
            command("validate",path,reject=why)
            negatives.append(new)
            (path/name).write_text(files[name],"utf8")
    table=("IP_ROUTES",[40*i+ofs for i in range(1,num) for ofs in range(16,40,4)],
           "native instance parameters mismatch") if special else None
    result=build(path,files,table,record=special)
    result.update(selects=num,negative=negatives)
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(["g474_step_c","f103_step_rs","f407_irq_c","g474_dma_rs","h743_dma_c","h743_irq_rs"],one,p.parse_args().out,3)
