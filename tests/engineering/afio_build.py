"""F103 remap groups and ADC input channels 10..15. No probe or output."""
from argparse import ArgumentParser
from pathlib import Path
import struct
import subprocess

from arm_fixture import ROOT, build, command, device_source, need, sha, suite, tamper
import scan_build

IOC=ROOT/"tests/host/fixtures/f103-afio.ioc"
CASES=["mixed","partial","can","analog"]


def make_ioc(path,partial):
    raw=IOC.read_text("utf8")
    if partial:
        raw=raw.replace("PE9.","PA8.").replace("PE8.","PA7.")
        raw=raw.replace("PC6.","PB5.").replace("TIM3_CH1","TIM3_CH2").replace("Generation1 CH1\nTIM3","Generation2 CH2\nTIM3")
        raw=raw.replace("PC10.","PD8.").replace("PC11.","PD9.")
    src=path.with_suffix(".ioc")
    src.write_text(raw,"utf8",newline="\n")
    opts=("--enable","USART1,USART2,USART3,TIM1,TIM2,TIM3,TIM4,I2C1","--endpoints","I2C1=0x52")
    status=command("assess",src,*opts)
    need(status["standard"]["starter"]["status"]=="PASS" and
         status["protected"]["configuration"]=="FAIL" and not status["automatic_fallback"],status["protected"])
    args=("new",path,"minimal","--owner","blink","--ioc",src,*opts)
    review=command(*args,"--preview")
    command(*args,"--review",review["review"])
    repeat=command("import-ioc",src,path)
    need(not repeat["changes"] and not repeat["conflicts"],repeat["conflicts"])
    hw=path/"hardware.toml"
    sys=path/"system.toml"
    text=hw.read_text("utf8").replace("speed_hz = 100000","speed_hz = 100000\nbus_clear = 1\nsingle_master = 1")
    owner='{device="I2C1",exclusive=true,rights=["manage"]}, '
    sys.write_text(sys.read_text("utf8").replace("permissions = [","permissions = ["+owner,1),"utf8")
    invalid=[("PB6","PA9"),("PD6","PA3"),("PD9" if partial else "PC11","PB11")]
    for a,b in invalid:
        need(a in text,a)
        hw.write_text(text.replace(a,b),"utf8")
        command("validate",path,reject="one F103 AFIO group")
    hw.write_text(text,"utf8")
    command("validate",path)
    return (0x1ede if not partial else 0x1a7e),sha(src)


def analog():
    files=scan_build.fixture("f103",False)
    source=files["hardware.toml"].replace("F103C8","F103RB").replace("LQFP48","LQFP64").replace("65536","131072")
    for i in range(4):
        source=source.replace(f"PA{i}",f"PC{i}").replace(f"_IN{i}\"",f"_IN{10+i}\"")
        source=source.replace(f"sample_ch{i}=",f"sample_ch{10+i}=")
        files["system.toml"]=files["system.toml"].replace(f"first={i},last={i},",f"first={10+i},last={10+i},")
    files["hardware.toml"]=source
    return files


def one(path,key):
    files={}
    ioc=None
    if key=="analog":
        files=analog()
        selection=0
    elif key=="can":
        root=ROOT/"examples/can_tickets"
        files={name:(root/name).read_text("utf8") for name in ["system.toml","echo.c"]}
        files["hardware.toml"]=device_source("f103")+'\n[pins]\nPB8="CAN1_RX"\nPB9="CAN1_TX"\n'+"""
[[devices]]
name="CAN1"
pins=["PB8","PB9"]
settings={init=1,external=1,tx_mode=1,bitrate=500000,sample_point=812,timeout_ticks=20,rx_id=0x123,rx2_id=0x80012345}
"""
        selection=0x4000
    else:
        selection,ioc=make_ioc(path,key=="partial")
    row=build(path,files)
    out=path/".ss/build"
    labels=subprocess.check_output(["arm-none-eabi-nm",out/"firmware.elf"]).decode().splitlines()
    offsets=[int(l.split()[0],16)-0x08000000 for l in labels if l.endswith(" ss_table_AFIO_PLAN")]
    if selection:
        data=(out/"firmware.bin").read_bytes()
        actual=struct.unpack_from("<I",data,offsets[0])[0]
        need(actual==selection,(key,hex(actual),hex(selection)))
        row["mutations_rejected"]+=tamper(path,"AFIO_PLAN",range(4),"AFIO selection mismatch")
        if ioc:
            base=next(int(l.split()[0],16)-0x08000000 for l in labels if l.endswith(" ss_table_IP_ROUTES"))
            word=struct.unpack_from("<I",data,base+36)[0]
            need((word>>9&127,word>>16&127)==(24,25),"I2C1 clear did not follow remap")
            row.update(rejected=3,ioc=ioc)
    else:
        need(not offsets,"default map should not retain an AFIO plan")
    row["mapr"]=hex(selection)
    return row


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--case",action="append",choices=CASES)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(args.case or CASES,one,args.out,3)
