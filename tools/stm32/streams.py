"""Audit only the selected DMA routes. Cube inputs never go into the installed SDK."""
import argparse
import json
from pathlib import Path
import re
import tomllib
import cube
from inventory import checked_file, require
from pads import CATALOG_PARTS, adapter
from silicon import ROOT, load

COMPACT = {k:v["dma_channels"] for k,v in load().items() if "dma_channels" in v}


def choices(family,spec):
    family=adapter(family)
    if family in COMPACT:
        require(type(spec) is int and 1<=spec<=63,"invalid compact DMA request")
        return [(i,spec) for i in range(1,COMPACT[family]+1)]
    if family=="h743" and isinstance(spec,dict):
        require(list(spec)==["bdma"] and type(spec["bdma"]) is int and 9<=spec["bdma"]<=14,
                "invalid BDMA multiplexer")
        return [(i,spec["bdma"]) for i in range(17,25)]
    if family in ("g474","h743"):
        require(type(spec) is int and 1<=spec<=127,"invalid multiplexer")
        return [(i,spec) for i in range(1,17)]
    result=[]
    for setting in spec.split():
        slot,sep,ch=setting.partition("@")
        require(1<=int(slot)<=(7 if family=="f103" else 16) and
                ((family=="f103" and not sep) or (family=="f407" and sep and 0<=int(ch)<=7)),
                "invalid static channel " + setting)
        result.append((int(slot),int(ch or 0)))
    return result


def verify(family,db,signal,routes):
    family=adapter(family)
    name=signal.partition("_")[0]
    entries=db["ip"][name]["dma"]
    direction="DMA_MEMORY_TO_PERIPH" if signal.endswith("_TX") else "DMA_PERIPH_TO_MEMORY"
    valid=[d for d in entries if d["signal"].partition(":")[0]==signal and direction in d["direction"]]
    for slot,channel in routes:
        if family in COMPACT:
            target=f"DMA1_Channel[1-{COMPACT[family]}]"
            ok=any(d["request_id"]==channel and target==d["resources"] for d in valid)
        elif family=="h743" and slot>16:
            ok=any(d["request_id"]==channel and d["resources"]=="BDMA_Channel[0-7]"
                   and d["request"]==["BDMA_REQUEST_"+signal] for d in valid)
        elif family in ("g474","h743"):
            target="DMA1_Channel[1-8]:DMA2_Channel[1-8]" if family=="g474" else "DMA1_Stream[0-7]:DMA2_Stream[0-7]"
            ok=any(d["request_id"]==channel and target==d["resources"] for d in valid)
        elif family=="f407":
            target=f"DMA{(slot-1)//8+1}_Stream{(slot-1)%8}"
            ok=any(d["resources"]==target and f"DMA_CHANNEL_{channel}" in d["channels"] for d in valid)
        else:
            ok=any(d["resources"]==f"DMA1_Channel{slot}" for d in valid)
        require(ok,f"unverified {family} {signal} {slot} {channel}")


def check(config,lab):
    count=0
    for family,rows in config.items():
        if lab:
            hal=Path(lab["parts"][adapter(family).upper()]["hal"])
            db=cube.details(Path(lab["mx"]),CATALOG_PARTS[family],hal)
        for signal,spec in rows.items():
            require(re.fullmatch(r"(?:SPI\d|I2C\d|US?ART\d|LPUART\d)_(?:RX|TX)|ADC\d",signal),"invalid signal")
            routes=choices(family,spec)
            count+=1
            if not lab:
                continue
            verify(family,db,signal,routes)
    return count


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local",type=Path)
    args=parser.parse_args()
    db=tomllib.loads(checked_file(ROOT/"platform/stm32/streams.toml").decode("utf8"))
    count=check(db,json.loads(checked_file(args.local)) if args.local else None)
    print("PASS",count,"DMA signals","against local CubeMX and HAL" if args.local else "source checks")
