"""GPIO and EXTI beyond the original board profiles, no attached hardware."""
import argparse
import json
import re
from pathlib import Path

from arm_fixture import build, command, device_source, need, policy, suite, tamper
from gpio_build import C

# Two GPIO directions, SPI with hardware CS, I2C with open-drain recovery.
CASES={
    "pe":("f103","F103VBT6",100,"E",6,8,None,None),
    "pc":("f103","F103RBT6",64,"C",2,7,None,None),
    "pi":("f407","F407IGT6",176,"I",6,8,("SPI2","PI0 PI1 PI2 PI3"),("I2C2","PH4 PH5")),
    "pg":("g474","G474QET6",128,"G",6,9,("SPI1","PG5 PG2 PG3 PG4"),("I2C3","PG7 PG8")),
    "pk":("h743","H743BIT6",208,"K",6,7,("SPI5","PK1 PK0 PJ11 PJ10"),("I2C4","PH11 PH12")),
    "ph":("h743","H743IIT6",176,"H",14,15,("SPI2","PI0 PI1 PI2 PI3"),("I2C3","PH7 PH8")),
}

def fixture(key):
    board,part,package,bank,rx,tx,spi,i2c=CASES[key]
    header=re.sub('mcu = .*',f'mcu = "STM32{part}"',device_source(board))
    header=re.sub('package = .*',f'package = "LQFP{package}"',header)
    dev="GPIO"+bank
    pins={f"P{bank}{rx}":"GPIO_Input",f"P{bank}{tx}":"GPIO_Output"}
    sections=[]
    grants=[]
    def append(name,pads,settings):
        sections.append(f'[[devices]]\nname = "{name}"\npins = {json.dumps(pads)}\nsettings = {{ init=1, {settings} }}\n')
    def grant(name,first,last,rights):
        grants.append(f'{{device="{name}",first={first},last={last},rights={json.dumps(rights)},exclusive=true}}')
    append(dev,list(pins),f"rising={1<<rx}, pull_up={1<<rx}, initial_high={1<<tx}")
    grant(dev,rx,rx,["read"])
    grant(dev,tx,tx,["write"])
    for item,roles,settings,lo in (
        (spi,"CS SCK MISO MOSI","mode=3, divider=16, hw_cs=1",0),
        (i2c,"SCL SDA","speed_hz=100000, rise_ns=180, single_master=1, bus_clear=1",82),
    ):
        if item:
            name,signals=item
            for pad,role in zip(signals.split(),roles.split(),strict=True):
                need(pad not in pins,pad)
                pins[pad]=f"{name}_{role}"
            append(name,signals.split(),settings)
            grant(name,lo,lo,["read","write"])
            if lo:
                grant(name,0,0,["manage"])
    hw=header+"\n[pins]\n"+"".join(f'{p} = "{s}"\n' for p,s in pins.items())+"\n"+"\n".join(sections)
    sys=policy("ports","client.c",",\n".join(grants),board!="f103").replace("stack_bytes = 16384","stack_bytes = 4096")
    code=C.replace("GPIOB",dev).replace("6u,",f"{rx}u,").replace("8u,",f"{tx}u,")
    return {"hardware.toml":hw,"system.toml":sys,"client.c":code}

def check(path,key,only):
    files=fixture(key)
    path.mkdir()
    for name,text in files.items():
        (path/name).write_text(text,"utf8")
    command("validate",path)
    board,part,package,bank,rx,tx,spi,i2c=CASES[key]
    rejects=0
    hw=files["hardware.toml"]
    smaller={"pe":("F103CBT6",48),"pc":("F103CBT6",48),"pi":("F407VGT6",100),
             "pg":("G474RET6",64),"ph":("H743ZIT6",144),"pk":("H743ZIT6",144)}
    alt,pkg=smaller[key]
    bad=hw.replace(part,alt).replace(f"LQFP{package}",f"LQFP{pkg}")
    (path/"hardware.toml").write_text(bad,"utf8")
    command("validate",path,reject="unavailable")
    rejects+=1
    if key in ("pg","ph","pk"):
        reserved={"pg":10,"ph":1,"pk":8}[key]
        bad=hw.replace(f"P{bank}{tx}",f"P{bank}{reserved}")
        (path/"hardware.toml").write_text(bad,"utf8")
        command("validate",path,reject="unavailable")
        rejects+=1
    (path/"hardware.toml").write_text(hw,"utf8")
    if only:
        print("PASS",part,bank,rejects,flush=True)
        return {}
    row=build(path,files,("EDGE_PLAN",[2,3],"EXTI route mismatch"))
    row["mutations_rejected"]+=tamper(path,"PINS",[0,1]+([16,19,48,51] if spi else []),"pad table mismatch")
    row.update(bank=bank,spi=spi,i2c=i2c,rejected=rejects)
    return row

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--prepare",action="store_true")
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--case",action="append",choices=CASES)
    args=parser.parse_args()
    need(not (args.prepare and args.out),"no evidence from --prepare")
    suite(args.case or list(CASES),lambda path,key:check(path,key,args.prepare),args.out,args.jobs)
