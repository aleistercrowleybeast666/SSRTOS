"""Turnaround policy, final open-drain pad and HDSEL in the target object."""
import argparse
import struct
from pathlib import Path
import ioc_start
from arm_fixture import build, command, device_source, policy, suite, tamper, need
from image_check import execute

PADS={"c031":"C031C6","c071":"C071RB","g071":"G071RB","f103":"F103CB","f411_p":"F411RE"}
CASES=list(PADS)+["f103_irq_c","f407_dma_c","g474_irq_rs","h743_dma_rs","h743_irq_c","f407_poll_c"]
# Only this suite's one-wire reference projects use a different console pad set.
ioc_start.UART="PA2.Mode=Half_duplex(single_wire_mode)\n"+ioc_start.UART.replace("PA3.Signal=USART2_RX\n","")
for key,part in PADS.items():
    ioc_start.CASES[key]=("STM32"+part+"T6","","USART2",[])


def table(image,name):
    data=image.read_bytes()
    elf=execute("arm-none-eabi-nm","-S",image)
    syms=[r.split()[:2] for r in elf.splitlines() if r.endswith(" ss_table_"+name)]
    need(len(syms)==1,name)
    addr,size=[int(x,16) for x in syms[0]]
    start=struct.unpack_from("<I",data,28)[0]
    step,count=struct.unpack_from("<HH",data,42)
    for idx in range(count):
        kind,offset,base,_,length=struct.unpack_from("<5I",data,start+step*idx)
        if kind==1 and base<=addr and addr+size<=base+length:
            pos=offset+addr-base
            return data[pos:pos+size]
    raise ValueError("table outside image")


def fixture(key):
    family,transport,language=key.split("_")
    config="init=1,single_wire=1,baud=57600"
    irq='irq=38' if transport=="irq" else ""
    if irq:
        config+=",event_irq=1,idle=1"
    if transport=="dma":
        config+=",dma_tx=1,dma_rx=1"
    hardware=device_source(family)+f"""
[pins]
PA2="USART2_TX"
[[devices]]
name="USART2"
pins=["PA2"]
{irq}
settings={{{config}}}
"""
    rights='"read","write"'+(',"dma"' if transport=="dma" else '')
    permission=f'    {{device="USART2",rights=[{rights}],exclusive=true}}'
    code_file="port."+language
    app=policy("wire",code_file,permission,family!="f103").replace("stack_bytes = 16384","stack_bytes = 4096")
    rxlen=3 if irq else 0
    if language=="rs":
        src=f"""#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn Client_Run() {{
    let h=HANDLE_USART2;
    if let Ok(token)=h.uart_{transport}_start(&[0x55,0x33],{rxlen},30) {{
        let _=h.bus_cancel(token);
    }}
}}
"""
    else:
        prefix='#include "ss_config.h"\n#include "ss_driver.h"\n\nvoid Client_Run(void)\n{\n    const SsId h=SS_DEVICE_USART2;\n'
        if transport=="poll":
            body="""    uint32_t word;
    if (ss_driver_uart_send_try(h, 7u) == SS_OK && ss_driver_uart_tx_complete_try(h) == SS_OK)
    {
        (void)ss_driver_uart_receive_try(h, &word);
    }
"""
        else:
            body=f"""    SsBusRequest request={{.tx_length=2,.rx_length={rxlen},.data={{0x55,0x33}}}};
    if (ss_driver_uart_{transport}_start(h, 0u, &request, 30u)==SS_OK)
    {{
        (void)ss_driver_bus_cancel(h, request.generation);
    }}
"""
        src=prefix+body+"}\n"
    return {"hardware.toml":hardware,"system.toml":app,code_file:src}


def one(path,key):
    if key in PADS:
        report=ioc_start.one(path,key,True)
        path=path/"移植 工作区"/"示例 1"
    else:
        path.mkdir()
        files=fixture(key)
        for name,content in files.items():
            (path/name).write_text(content,"utf8")
        command("validate",path)
        opts=["single_wire=2","single_wire=1,lin=10","single_wire=1,hw_flow=1",
              "single_wire=1,rs485=1","single_wire=1,swap=1"]
        for bad in opts:
            (path/"hardware.toml").write_text(files["hardware.toml"].replace("single_wire=1",bad),"utf8")
            command("validate",path,reject="event_irq=1 requires" if "_irq_" in key and "lin=" in bad else "SS208")
        (path/"hardware.toml").write_text(files["hardware.toml"],"utf8")
        (path/"system.toml").write_text(files["system.toml"].replace('"read","write"','"write"'),"utf8")
        command("validate",path,reject="grants must match" if "_dma_" in key else "single_wire")
        report=build(path,files)
        report["negative"]=len(opts)+1
    image=path/".ss/build/firmware.elf"
    pad=table(image,"PINS")
    need(len(pad)==8 and pad[:3]==bytes([0,2,4 if key.startswith("f103") else 2]) and pad[4]==1,list(pad))
    w=struct.unpack("<10I",table(image,"IP_ROUTES"))
    need(w[5]&12==12 and w[7]==8 and w[9]&(1<<18),w)
    report.update(pad=list(pad),cr3=w[7])
    report["mutations_rejected"]+=tamper(path,"IP_ROUTES",[20,28,38],"native instance parameters mismatch")
    report["mutations_rejected"]+=tamper(path,"PINS",[2,4],"pad table mismatch")
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--case",action="append")
    args=p.parse_args()
    suite(args.case or CASES,one,args.out,3)
