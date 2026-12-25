"""G4 category boundaries. Offline work only. No device writes."""
import argparse
from pathlib import Path
import re
from arm_fixture import build, command, need, suite
import burst_build
from variant_build import PARTS


def run(path, part):
    row=PARTS[part]
    files=burst_build.fixture("g474",False)
    cfg=files["hardware.toml"].replace("STM32G474RET6",part)
    cfg=cfg.replace("LQFP64",row["package"])
    small=row["g4_category"]==2
    cfg=re.sub(r"flash_bytes = \d+",f'flash_bytes = {row["flash_bytes"]}',cfg)
    cfg=re.sub(r"ram_bytes = \d+",f'ram_bytes = {1024 * (row["ram"] or 96)}',cfg)
    files["hardware.toml"]=cfg.replace("dma_tx_slot=7","dma_tx_slot=9") if small else cfg
    path.mkdir()
    if small:
        for name,body in files.items():
            (path/name).write_text(body,encoding="utf8")
        for hole in (7,8,15,16):
            (path/"hardware.toml").write_text(cfg.replace("dma_tx_slot=7",f"dma_tx_slot={hole}"),encoding="utf8")
            command("validate",path,reject="unsupported DMA route")
    table=("BURST_PLAN",range(8),"DMA owner, slot, request or staging mismatch") if part=="STM32G431RBT6" else None
    result=build(path,files,table)
    gen=(path/".ss/build/bindings.rs").read_text("utf8")
    dma="G431" if small else "G474"
    need(f"DMA_MAP:ss_stm32::bus::burst::Map=ss_stm32::bus::burst::{dma};" in gen,"wrong DMA map")
    result.update(dma_map=dma,category=row["g4_category"],holes_rejected=4 if small else 0)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    suite(["STM32G431RBT6","STM32G441RBT6","STM32G471RET6","STM32G491RCT6",
           "STM32G4A1RET6","STM32G474RET6"],run,args.out,2)
