"""Cross-check the final DMA table for Armv6-M, without accessing a device."""
import argparse
from pathlib import Path
import json
import re

from arm_fixture import command, policy, build, suite, need
from burst_build import PADS, RS

PARTS={"c031":("STM32C031C6T6",3),"c071":("STM32C071KBT6",5),"g071":("STM32G071KBT6",7)}


def fixture(path,key):
    board=key.split("_")[0]
    part,limit=PARTS[board]
    command("new",path,"minimal","--mcu",part)
    header=(path/"hardware.toml").read_text("utf8").split("devices =")[0].split("[pins]")[0]
    declarations=[]
    pads=[]
    grants=[]
    def use(name,roles,options,range_=""):
        pins=[p.split(".")[0] for p in PADS[board][name][0].split()]
        pads.extend(f'{pin}="{name}_{role}"' for pin,role in zip(pins,roles,strict=True))
        declarations.append(f'[[devices]]\nname="{name}"\npins={json.dumps(pins)}\n'
                            f'settings={{init=1,dma_tx=1,dma_rx=1,{options}}}\n')
        grants.append(f'    {{device="{name}",{range_}rights=["read","write","dma"],exclusive=true}}')
    app=RS
    if key=="c031_i2c":
        use("I2C1",["SCL","SDA"],"dma_rx_slot=3,speed_hz=100000","first=82,last=82,")
        app=re.sub("(?m)^ +(?:let [us]=|if [us]\\.).*\n","",app)
    else:
        use("USART2",["TX","RX"],f"baud=115200,idle=1,dma_tx_slot={limit}")
        if limit>=5:
            use("SPI1",["CS","SCK","MISO","MOSI"],"data_bits=16,mode=3")
        else:
            app=re.sub("(?m)^ +(?:let s=|if s\\.).*\n","",app)
        if limit>=7:
            use("I2C1",["SCL","SDA"],"dma_rx_slot=6,speed_hz=100000","first=82,last=82,")
        else:
            app=re.sub("(?m)^ +(?:let i=|if i\\.).*\n","",app)
    system=policy("compact_dma","client.rs",",\n".join(grants),False).replace("stack_bytes = 16384","stack_bytes = 2048")
    hardware=header+"\n[pins]\n"+"\n".join(pads)+"\n\n"+"\n".join(declarations)
    return {"hardware.toml":hardware,"system.toml":system,"client.rs":app}


def one(path,key):
    files=fixture(path,key)
    board=key.split("_")[0]
    limit=PARTS[board][1]
    for name,text in files.items():
        (path/name).write_text(text,"utf8")
    target=path/"hardware.toml"
    h=files["hardware.toml"]
    original=f"_slot={limit}"
    need(original in h,key)
    target.write_text(h.replace(original,f"_slot={limit+1}"),"utf8")
    command("validate",path,reject="DMA")
    target.write_text(h,"utf8")
    table=("BURST_PLAN",range(8),"DMA owner, slot, request or staging mismatch") if key=="g071" else None
    result=build(path,files,table)
    result.update(last_channel=limit,outside_rejected=True)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--out",type=Path)
    suite([*PARTS,"c031_i2c"],one,parser.parse_args().out,3)
