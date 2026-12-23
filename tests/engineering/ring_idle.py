"""UART IDLE plus circular DMA. Run against a source tree, never a probe."""
import argparse
from pathlib import Path

from arm_fixture import build, suite
import ring_build

def one(path, key):
    family, mode, policy = key.split("_")
    if policy == "base":
        return ring_build.one(path,family+"_"+mode)
    files = ring_build.fixture(family,mode)
    old = "dma_circular=1"
    # Leave the second ring in full-half mode to check optional behavior.
    files["hardware.toml"] = files["hardware.toml"].replace(old, old+",idle=1", 1)
    table=("IP_ROUTES",[38,78],"native instance parameters mismatch") if family=="h743" else None
    result=build(path,files,table,record=family=="g474")
    result["short_tails"]=["USART2"]
    if mode=="protected":
        result["half_only"]=["USART1"]
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(["g474_mixed_base","f103_standard_idle","f407_protected_idle","h743_protected_idle","g474_protected_idle"],
          one,p.parse_args().out,3)
