"""Compile finite I2C target requests and independently inspect the final route."""
import argparse
import struct
from pathlib import Path
from arm_fixture import build, command, device_source, need, policy, suite, tamper
from image_check import execute
import ioc_start
import spi_single

IOC="PB6.Signal=I2C1_SCL\nPB7.Signal=I2C1_SDA\nI2C1.OwnAddress=66\nI2C1.OwnAddress1=132\n"
FILTER="I2C1.I2C_Coeff_DF=2\nI2C1.Analog_Filter=I2C_ANALOGFILTER_DISABLE\n"
for name,part in [("f411_ioc_p","F411RE"),("c031_ioc","C031C6"),("g071_ioc","G071RB")]:
    ioc_start.CASES[name]=("STM32"+part+"T6",IOC+FILTER,"USART2,I2C1",[])
CASES=["f103_irq_c","f407_step_rs","f407_irq_c","g474_step_c","g474_irq_rs","h743_irq_c",
       "h743_step_rs","f411_ioc_p","c031_ioc","g071_ioc"]


def route(project,filtered,irq):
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
            selected=[entry for entry in rows if entry[0]==0x40005400]
            need(len(selected)==1,rows)
            control,flags=selected[0][-2:]
            need(control==0x80000042 | (0x32000000 if filtered else 0),selected)
            need(bool(flags>>31)==irq and not flags&((1<<26)|(1<<23)),selected)
            return list(selected[0][4:])
    raise ValueError("route not backed by a load segment")


def one(path,key):
    if "ioc" in key:
        result=ioc_start.one(path,key,True)
        project=path/"移植 工作区"/"示例 1"
        result["target"]=route(project,True,False)
        need(any(g["device"]=="I2C1" and g["first"]==g["last"]==66 for g in result["grants"]),"missing own address")
        if key=="f411_ioc_p":
            result["mutations_rejected"]+=tamper(project,"IP_ROUTES",[32,35],"native instance parameters mismatch")
        return result
    family,transport,lang=key.split("_")
    irq=transport=="irq"
    pins=("PB8","PB9") if family=="g474" else ("PB6","PB7")
    cfg="init=1, slave_address=66, speed_hz=100000"
    if irq:
        cfg+=", event_irq=1"
    else:
        cfg+=", frame_bytes=256"
    hardware=device_source(family)+f"""
[pins]
{pins[0]}="I2C1_SCL"
{pins[1]}="I2C1_SDA"
[[devices]]
name="I2C1"
pins=["{pins[0]}","{pins[1]}"]
{'irq=31' if irq else ''}
settings={{{cfg}}}
"""
    grant='    {device="I2C1",first=66,last=66,rights=["read","write"],exclusive=true}'
    file="reply."+lang
    app=policy("rx",file,grant,family!="f103").replace("stack_bytes = 16384","stack_bytes = 4096")
    source=spi_single.C.replace("spi_start(id, 0","i2c_start(id, 66") if lang=="c" else (
        spi_single.RS.replace("    RX\n","").replace("spi_exchange_start(0","i2c_start_at(66").replace("TXCOUNT], 0","TXCOUNT], 4"))
    source=source.replace("TXCOUNT","2").replace("RXCOUNT","4").replace("SPI1","I2C1")
    files={"hardware.toml":hardware,"system.toml":app,file:source}
    path.mkdir()
    for name,raw in files.items():
        (path/name).write_text(raw,"utf8")
    command("validate",path)
    hw=path/"hardware.toml"
    for bad in ["7","120","66,address_bits=10","66,single_master=1,bus_clear=1"]:
        hw.write_text(hardware.replace("slave_address=66","slave_address="+bad),"utf8")
        command("validate",path,reject="I2C")
    hw.write_text(hardware,"utf8")
    for a,b in [('last=66','last=67'),('exclusive=true','exclusive=false'),('"read","write"','"manage"')]:
        (path/"system.toml").write_text(app.replace(a,b),"utf8")
        command("validate",path,reject="I2C")
    result=build(path,files,("IP_ROUTES",[24,32,35,39],"native instance parameters mismatch"))
    result.update(negative=7,target=route(path,False,irq))
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--case",action="append")
    args=p.parse_args()
    suite(args.case or CASES,one,args.out,3)
