"""Mixed and standalone circular RX. Tests run without a board."""
import argparse
from pathlib import Path
from arm_fixture import build,command,device_source,policy,suite,tamper
from uart_build import SOURCE,device

RS="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    loop {
        let _=HANDLE_USART2.uart_read_try();
        let _=HANDLE_USART1.uart_read_try();
        let _=HANDLE_USART3.uart_read_try();
        if ss::sleep(1).is_err(){return}
    }
}
"""


def fixture(board,mode):
    mixed=mode!="standard"
    members=["USART2","USART1","USART3"] if mixed else ["USART2"]
    pads,parts,grants=[],[],[]
    for key in members:
        signals,desc=device(board,key)
        dma=key!="USART3"
        if dma:
            desc="\n".join(line for line in desc.splitlines() if not line.startswith("irq="))
            desc=desc.split("settings=")[0]+'settings={init=1,baud=115200,dma_rx=1,dma_tx=1,dma_circular=1}\n'
        pads.extend(signals)
        parts.append(desc)
        bits='"read","write","dma"' if dma else '"read","write"'
        grants.append(f'    {{device="{key}",rights=[{bits}],exclusive=true}}')
    project="client.rs" if mixed else "client.c"
    sys=policy("ring",project,",\n".join(grants),mode=="protected").replace("stack_bytes = 16384","stack_bytes = 4096")
    hw=device_source(board)+"\n[pins]\n"+"\n".join(pads)+"\n\n"+"\n".join(parts)
    return {"system.toml":sys,"hardware.toml":hw,project:RS if mixed else SOURCE.replace("INPUTS","SS_DEVICE_USART2")}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode)
    test=key=="g474_mixed"
    if test:
        path.mkdir()
        for name,value in files.items():
            (path/name).write_text(value,"utf8")
        for name,old,new,label in [
            ("hardware.toml","dma_circular=1","dma_circular=2","dma_circular"),
            ("hardware.toml","dma_circular=1","dma_circular=1,idle=1","dma_circular"),
            ("hardware.toml","dma_rx=1","dma_rx=0","dma_circular"),
            ("hardware.toml","dma_circular=1","dma_circular=1,rx_irq=1","IRQ"),
            ("system.toml",',"dma"',"","DMA"),
            ("system.toml","exclusive=true","exclusive=false","DMA")
        ]:
            file=path/name
            assert old in files[name]
            file.write_text(files[name].replace(old,new,1),"utf8")
            command("validate",path,reject=label)
            file.write_text(files[name],"utf8")
    check=("RING_IDS",[0,1,2,3],"UART circular DMA index mismatch") if test else None
    r=build(path,files,check,record=test)
    if test:
        r["mutations_rejected"]+=tamper(path,"IP_ROUTES",[38,78],"native instance parameters mismatch")
        r["mutations_rejected"]+=tamper(path,"BURST_PLAN",[4,5,7,12,13,15],"DMA owner, slot, request or staging mismatch")
    return r


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","g474_mixed","f407_standard","h743_standard",
           "f407_protected","g474_protected","h743_protected"],one,args.out,3)
