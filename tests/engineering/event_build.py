"""Exercise interrupt dispatch and replay corrected H743 SPI polling and DMA images."""
from pathlib import Path
import argparse
import re
import tomllib

import bus_build
import burst_build
from arm_fixture import ROOT,build,command,suite

CHIPS=tomllib.loads((ROOT/"platform/stm32/silicon.toml").read_text("utf8"))


def one(path,key):
    board,mode,method=key.split("_")
    if method=="dma":
        return build(path,burst_build.fixture(board,mode=="protected"))
    files,controllers=bus_build.fixture(board,mode=="protected")
    if method=="poll":
        return build(path,files)
    text=files["hardware.toml"]
    for name in controllers:
        irq=CHIPS[board]["instances"][name][-1]
        text=text.replace(f'name="{name}"\n',f'name="{name}"\nirq={irq}\n')
    files["hardware.toml"]=text.replace("settings={init=1,","settings={init=1,event_irq=1,")
    test=key=="g474_standard_irq"
    if test:
        path.mkdir()
        for name,body in files.items():
            (path/name).write_text(body,"utf8")
        for old,new,label in [("event_irq=1","event_irq=2","event_irq"),
                              ("event_irq=1","event_irq=1,dma_rx=1,dma_tx=1","event_irq"),
                              ("irq=35\n","","event_irq"),
                              ("irq=33","irq=32","conflicting IRQ")]:
            hw=files["hardware.toml"].replace(old,new,1)
            assert files["hardware.toml"]!=hw
            (path/"hardware.toml").write_text(hw,"utf8")
            command("validate",path,reject=label)
    report=build(path,files,("BUS_VECTORS",range(4),"SPI/I2C event vector mismatch") if test else None,record=test)
    report["irqs"]=[int(i) for i in re.findall(r"(?m)^irq=(\d+)",files["hardware.toml"])]
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    standard=[f"{name}_standard_irq" for name in ("g474","f103","f407","h743")]
    standard.extend(["h743_standard_dma","h743_standard_poll"])
    protected=[f"{name}_protected_irq" for name in ("f407","g474","h743")]
    protected.extend(["h743_protected_dma","h743_protected_poll"])
    suite(standard+protected,one,args.out,3)
