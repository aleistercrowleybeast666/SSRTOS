"""H743 SPI v3 uses internal SSI whenever software manages NSS, even for no_cs."""
from pathlib import Path
import argparse
from arm_fixture import command, policy, device_source, build, suite
from multics_build import C, RS


def one(path,key):
    method,lang=key.split("_")
    path.mkdir()
    hw=device_source("h743")+"""
[pins]
PA5="SPI1_SCK"
PA6="SPI1_MISO"
PA7="SPI1_MOSI"
[[devices]]
name="SPI1"
pins=["PA5","PA6","PA7"]
"""
    if method=="irq":
        hw+="irq=35\n"
    options={"step":"","irq":",event_irq=1","dma":",dma_rx=1,dma_tx=1"}[method]
    hw+="settings={init=1,divider=16,no_cs=1"+options+"}\n"
    rights='"read","write"'+(',"dma"' if method=="dma" else '')
    grants=f'   {{device="SPI1",first=0,last=0,rights=[{rights}],exclusive=true}},'
    file="client."+lang
    cfg=lambda mode: policy("unmanaged",file,grants,mode).replace("stack_bytes = 16384","stack_bytes = 4096")
    (path/"hardware.toml").write_text(hw,"utf8")
    (path/"system.toml").write_text(cfg(True),"utf8")
    (path/file).write_text((C if lang=="c" else RS).replace("NUM_TARGETS","1"),"utf8")
    command("validate",path,reject="external chip select lifecycle")
    report=build(path,{"system.toml":cfg(False)},("IP_ROUTES",[12,13,14,15],"native instance route mismatch"))
    report["protected_no_cs"]="rejected"
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(["step_c","irq_rs","dma_c"],one,p.parse_args().out,3)
