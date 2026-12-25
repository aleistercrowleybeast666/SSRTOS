"""I2C v1 DMA proof and target images. No hardware or external devices."""
from pathlib import Path
import argparse
import json
import tomllib

import ioc_start
from arm_fixture import build, command, need, suite
from i2c_ten_build import fixture

BASE = """PB6.Signal=I2C1_SCL
PB7.Signal=I2C1_SDA
I2C1.ClockSpeed=80000
Dma.Request0=I2C1_RX
Dma.Request1=I2C1_TX
"""
F1 = BASE+"""Dma.I2C1_RX.0.Instance=DMA1_Channel7
Dma.I2C1_TX.1.Instance=DMA1_Channel6
"""
F4 = BASE+"""Dma.I2C1_RX.0.Instance=DMA1_Stream0
Dma.I2C1_RX.0.Channel=DMA_CHANNEL_1
Dma.I2C1_TX.1.Instance=DMA1_Stream7
Dma.I2C1_TX.1.Channel=DMA_CHANNEL_1
"""
for key, part, body in [
        ("f103_ioc", "STM32F103CBT6", F1),
        ("f407_ioc_p", "STM32F407VET6", F4)]:
    ioc_start.CASES[key] = (part, body, "USART2,I2C1", ["--endpoints", "I2C1=0x3c"])


def check(path, key):
    ioc = "_ioc" in key
    board = key.split("_")[0]
    if ioc:
        result = ioc_start.one(path, key, True)
        path = path/"移植 工作区"/"示例 1"
        dev = tomllib.loads((path/"hardware.toml").read_text("utf8"))["devices"]
        cfg = next(d["settings"] for d in dev if d["name"]=="I2C1")
        need(cfg["dma_rx"]==cfg["dma_tx"]==1 and cfg["speed_hz"]==80000,cfg)
        grant = next(g for g in result["grants"] if g["device"]=="I2C1")
        need(grant["first"]==grant["last"]==60 and "dma" in grant["rights"],grant)
        expected = [6,0,7,0] if board=="f103" else [8,1,1,1]
    else:
        files=fixture(board+"_dma_"+key.split("_")[-1])
        name, scl, sda, expected = {
            "f103_dma_c":("I2C2","PB10","PB11",[4,0,5,0]),
            "f407_dma_rs":("I2C3","PA8","PC9",[5,3,3,3]),
            "f407_dma_c":("I2C2","PB10","PB11",None),
        }[key]
        files={k:v.replace("I2C1",name).replace("PB6",scl).replace("PB7",sda)
               .replace("address_bits=10","address_bits=10,speed_hz=80000") for k,v in files.items()}
        first=key=="f407_dma_c"
        if first:
            path.mkdir()
            for k,v in files.items():
                (path/k).write_text(v,"utf8")
            hw=files["hardware.toml"]
            for extra,reason in [("event_irq=1","event_irq"),("dma_rx_slot=1","DMA"),("dma_circular=1","UART")]:
                (path/"hardware.toml").write_text(hw.replace("dma_tx=1","dma_tx=1,"+extra),"utf8")
                command("validate",path,reject=reason)
            (path/"hardware.toml").write_text(hw,"utf8")
            (path/"system.toml").write_text(files["system.toml"].replace(',"dma"',''),"utf8")
            command("validate",path,reject="DMA")
        proof=("BURST_PLAN",range(8),"DMA owner, slot, request or staging mismatch")
        result=build(path,files,proof if first else None,record=first)
        result["negative_configs"]=4 if first else 0
    staging=json.loads((path/".ss/build/image.json").read_bytes())["burst_staging"]
    need(staging["bytes"]==128 and len(staging["routes"])==1,staging)
    row=staging["routes"][0]
    if expected is not None:
        need(row[2:6]==expected,row)
    else:
        need(row[2:6] in ([8,7,3,7],[8,7,4,7]),row)
    result["plan"]=row
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--jobs",type=int,default=3)
    args=p.parse_args()
    suite(["f103_ioc","f407_ioc_p","f407_dma_c","f103_dma_c","f407_dma_rs"],check,args.out,args.jobs)
