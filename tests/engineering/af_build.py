"""Check real selected AF numbers and I2C recovery fields in linked ARM images."""
from argparse import ArgumentParser
from pathlib import Path
import struct
import subprocess
from arm_fixture import ROOT, build, command, need, suite, sha, tamper

M0=(ROOT/"tests/host/fixtures/c071-af.ioc").read_text("utf8")
F4="""Mcu.CPN=STM32F411VET6
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI
PA15.Signal=USART1_TX
PB3.Signal=USART1_RX
PB10.Signal=I2C2_SCL
PB9.Signal=I2C2_SDA
PB12.Signal=SPI2_NSS
PC7.Signal=SPI2_SCK
PB14.Signal=SPI2_MISO
PB15.Signal=SPI2_MOSI
SPI2.Mode=SPI_MODE_MASTER
SPI2.NSS=SPI_NSS_HARD_OUTPUT
"""
H7="""Mcu.CPN=STM32H743ZIT6
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI
PG8.Signal=SPI6_NSS
PG12.Signal=SPI6_MISO
PG13.Signal=SPI6_SCK
PG14.Signal=SPI6_MOSI
SPI6.Mode=SPI_MODE_MASTER
SPI6.NSS=SPI_NSS_HARD_OUTPUT
PF0.Signal=I2C2_SDA
PF1.Signal=I2C2_SCL
"""
CASES=["miso","mosi","sck","f411","h743"]


def fixture(key):
    if key=="h743":
        return H7,"SPI6,I2C2",{"PG8":5,"PG12":5,"PG13":5,"PG14":5,"PF0":4,"PF1":4},(81,80)
    if key=="f411":
        return F4,"SPI2,I2C2,USART1",{"PA15":7,"PB3":7,"PB10":4,"PB9":9,"PB12":5,"PC7":5,"PB14":5,"PB15":5},(26,25)
    af={"PA4":0,"PA5":0,"PB6":9,"PA7":0,"PA8":12,"PB7":14,"PB9":6,"PC4":1,"PC5":1}
    raw=M0
    if key!="miso":
        old,number=("PA7",8) if key=="mosi" else ("PA5",10)
        raw=raw.replace("PB6.Signal","PA6.Signal").replace(old+".Signal","PB6.Signal")
        af["PB6"]=number
        af["PA6"]=af.pop(old)
    return raw,"SPI1,I2C1,USART1,TIM3",af,(23,25)


def inspect(out,expected,clear):
    symbols=subprocess.check_output(["arm-none-eabi-nm","-S",out/"firmware.elf"]).decode().splitlines()
    data=(out/"firmware.bin").read_bytes()
    def rows(name,width):
        cols=next(s.split() for s in symbols if s.endswith(" ss_table_"+name))
        offset,size=int(cols[0],16)-0x08000000,int(cols[1],16)
        need(0<=offset<=len(data)-size and size%width==0,"invalid layout")
        return [data[i:i+width] for i in range(offset,offset+size,width)]
    actual={}
    for bank,index,mode,af,*_ in rows("PINS",8):
        pad=f"P{chr(bank+65)}{index}"
        need(mode==2 and pad not in actual,pad)
        actual[pad]=af
    need(actual==expected,(actual,expected))
    words=[struct.unpack_from("<I",r,36)[0] for r in rows("IP_ROUTES",40)]
    need(any(v&(1<<23) and (v>>9&127,v>>16&127)==clear for v in words),("bad SCL/SDA",words))


def one(path,key):
    raw,names,pads,clear=fixture(key)
    source=path.with_suffix(".ioc")
    source.write_text(raw,encoding="utf8",newline="\n")
    i2c="I2C2" if key in ("f411","h743") else "I2C1"
    template,owner=("protected_app","client") if i2c=="I2C2" else ("minimal","blink")
    flags=["--enable",names,"--endpoints",i2c+"=0x52"]
    if key=="h743":
        flags.append("--ldo")
    args=("new",path,template,"--owner",owner,"--ioc",source,*flags)
    preview=command(*args,"--preview")
    command(*args,"--review",preview["review"])
    repeat=command("import-ioc",source,path,*(["--ldo"] if key=="h743" else []))
    need(not repeat["changes"] and not repeat["conflicts"],repeat["conflicts"])
    hw=path/"hardware.toml"
    sys=path/"system.toml"
    text=hw.read_text("utf8")
    section=text.index("name = "+'"'+i2c+'"')
    location=text.index("[devices.settings]",section)+len("[devices.settings]")
    hw.write_text(text[:location]+"\nsingle_master = 1\nbus_clear = 1"+text[location:],"utf8")
    permissions=f'{{device="{i2c}",exclusive=true,first=0,last=0,rights=["manage"]}}, '
    text=sys.read_text("utf8")
    pos=text.index("permissions = [")+len("permissions = [")
    sys.write_text(text[:pos]+permissions+text[pos:],"utf8")
    command("validate",path)
    row=build(path,{})
    inspect(path/".ss/build",pads,clear)
    row["mutations_rejected"]=tamper(path,"PINS",[8*i+3 for i in range(len(pads))],"pad table mismatch")
    row.update(pins=pads,clear_scl_sda=list(clear),ioc=sha(source),reimport=True)
    return row


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--case",action="append",choices=CASES)
    args=parser.parse_args()
    suite(args.case or CASES,one,args.out,3)
