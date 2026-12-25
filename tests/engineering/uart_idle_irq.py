"""Fixed and variable UART interrupt receipts against the same ABI. No hardware."""
import argparse
from pathlib import Path
import json
from arm_fixture import build, command, need, suite
from uart_build import GROUPS, fixture
from uart_events import SOURCE

RS="""#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn Client_Run() {
    for port in [HANDLES] {
        if let Ok(key)=port.uart_irq_start(&[7,1], 32, 8) {
            if port.bus_poll_try(key).is_err() { let _=port.bus_cancel(key); }
        }
    }
}
"""


def one(path, key):
    board,mode,language=key.split("_")
    files=fixture(board,mode=="protected")
    hw=files["hardware.toml"].replace("rx_irq=1","event_irq=1").replace("data_bits=8, parity=1","data_bits=9, parity=0",1)
    if language=="rs":
        del files["reader.c"]
        files["system.toml"]=files["system.toml"].replace("reader.c","reader.rs")
        files["reader.rs"]=RS.replace("HANDLES",",".join("HANDLE_"+k for k in GROUPS[board]))
    else:
        files["reader.c"]=SOURCE.replace("INPUTS",",".join("SS_DEVICE_"+k for k in GROUPS[board])).replace("rx_length = 2","rx_length = 32")
    fixed = key=="f407_standard_c"
    if fixed:
        hw=hw.replace(", idle=1","")
    files["hardware.toml"]=hw
    test=key=="h743_protected_c"
    if test:
        path.mkdir()
        system=path/"system.toml"
        system.write_text(files["system.toml"],"utf8")
        for config in [hw.replace("event_irq=1","event_irq=1,rx_irq=1",1),
                       hw.replace("event_irq=1","event_irq=1,dma_tx=1",1),
                       hw.replace("event_irq=1","event_irq=0",1)]:
            (path/"hardware.toml").write_text(config,"utf8")
            command("validate",path,reject="IDLE requires" if "event_irq=0" in config else "event_irq=1 requires")
    result=build(path,files,("IP_ROUTES",[36,38],"native instance parameters mismatch") if test else None,record=test)
    image=json.loads((path/".ss/build/image.json").read_bytes())
    need(not image["burst_staging"] and not image["bdma_staging"], "IRQ unexpectedly allocated DMA")
    result.update(ports=GROUPS[board],fixed_only=fixed,negative=3 if test else 0)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["h743_protected_c","g474_protected_rs","f407_standard_c","f103_standard_c","f407_protected_c"],
          one,args.out,3)
