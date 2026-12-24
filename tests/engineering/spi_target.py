"""Slave mode is an external-clock contract, checked here without generating traffic."""
import argparse
import struct
from pathlib import Path
from arm_fixture import build,command,device_source,need,policy,suite
from image_check import execute
import ioc_start
import spi_single

IOC=ioc_start.SPI.replace("SPI_NSS_HARD_OUTPUT","SPI_NSS_HARD_INPUT").replace("SPI_MODE_MASTER","SPI_MODE_SLAVE")
ioc_start.CASES["f407_ioc_p"]=("STM32F407VET6",IOC,"USART2,SPI2",[])
ioc_start.CASES["g071_ioc"]=("STM32G071RBT6",IOC,"USART2,SPI2",[])
# Independent reference for PB12 hardware NSS, not the generated database.
IDR={"f103":0x40010c08,"f407":0x40020410,"g474":0x48000410,"h743":0x58020410,"g071":0x50000410}
CASES=["f103_irq_c","f103_dma_c","f407_ioc_p","g071_ioc","f407_dma_rs","g474_irq_rs","g474_dma_c",
       "h743_irq_c","h743_dma_rs","h743_step_c"]


def route(project,family,bits,irq):
    path=project/".ss/build/firmware.elf"
    raw=path.read_bytes()
    elf=execute("arm-none-eabi-nm","-S",path)
    symbols=[r.split()[:2] for r in elf.splitlines() if r.endswith(" ss_table_IP_ROUTES")]
    need(len(symbols)==1,"IP_ROUTES")
    addr,size=[int(x,16) for x in symbols[0]]
    need(size%40==0 and size>0,"route table length")
    table=struct.unpack_from("<I",raw,28)[0]
    step,count=struct.unpack_from("<HH",raw,42)
    for n in range(count):
        kind,start,base,_,length=struct.unpack_from("<5I",raw,table+step*n)
        if kind==1 and base<=addr and addr+size<=base+length:
            offset=start+addr-base
            rows=[struct.unpack_from("<10I",raw,offset+idx) for idx in range(0,size,40)]
            selected=[entry for entry in rows if entry[0]==0x40003800]
            need(len(selected)==1,(family,rows))
            _,a,c,bsrr,idr,flags=selected[0][4:]
            need((bsrr,idr,flags)==(0,IDR[family],bits|128|12<<8|int(irq)<<31),selected)
            if family=="h743":
                need(c&((1<<29)|(1<<28)|(1<<26)|(1<<22))==0 and a&31==bits-1,selected)
            else:
                need(a&(4|64|512)==0 and c&4==0,selected)
                if family in ("f103","f407"):
                    need(bool(a&2048)==(bits==16),selected)
                else:
                    need((c>>8)&15==bits-1,selected)
            return {"nss":"PB12","idr":hex(idr),"bits":bits,"raw_words":list(selected[0][4:])}
    raise ValueError("route not backed by a load segment")


def one(path,key,compile_image=True):
    family=key.split("_")[0]
    if "ioc" in key:
        result=ioc_start.one(path,key,True)
        result["slave"]=route(path/"移植 工作区"/"示例 1",family,8,False)
        return result
    family,transport,lang=key.split("_")
    irq=transport=="irq"
    dma=transport=="dma"
    bits=32 if family=="h743" else 16 if dma else 8
    cfg=f"init=1, slave=1, hw_cs=1, data_bits={bits}, mode=3, lsb_first=1"
    cfg+=(", event_irq=1" if irq else ", dma_tx=1, dma_rx=1" if dma else "")
    hardware=device_source(family)+f"""
[pins]
PB12="SPI2_CS"
PB13="SPI2_SCK"
PB14="SPI2_MISO"
PB15="SPI2_MOSI"
[[devices]]
name="SPI2"
pins=["PB13","PB14","PB12","PB15"]
{'irq=36' if irq else ''}
settings={{{cfg}}}
"""
    extra=',"dma"' if dma else ""
    grant=f'    {{device="SPI2",rights=["read","write"{extra}],exclusive=true}}'
    file="exchange."+lang
    app=policy("rx",file,grant,family!="f103").replace("stack_bytes = 16384","stack_bytes = 4096")
    source=spi_single.C if lang=="c" else spi_single.RS.replace("    RX\n","").replace("TXCOUNT], 0","TXCOUNT], 4")
    source=source.replace("TXCOUNT","4").replace("RXCOUNT","4").replace("SPI1","SPI2")
    files={"hardware.toml":hardware,"system.toml":app,file:source}
    path.mkdir()
    for name,raw in files.items():
        (path/name).write_text(raw,"utf8")
    command("validate",path)
    hw=path/"hardware.toml"
    for bad,why in [("hw_cs=0","SPI slave"),("hw_cs=1,divider=4","SPI slave"),
                    ("hw_cs=1,cs1_mode=2","SPI slave"),("hw_cs=1,half_duplex=1","pin set"),
                    ("hw_cs=1,no_cs=1","SS208"),("hw_cs=1,slave_X=2","SS208")]:
        hw.write_text(hardware.replace("hw_cs=1",bad),"utf8")
        command("validate",path,reject=why)
    if not compile_image:
        hw.write_text(hardware,"utf8")
        return None
    table=("IP_ROUTES",[20,24,28,32,33,34,36,37],"native instance parameters mismatch")
    result=build(path,files,table if transport!="step" else None)
    result.update(negative=6,slave=route(path,family,bits,irq))
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--case",action="append")
    args=p.parse_args()
    suite(args.case or CASES,one,args.out,3)
