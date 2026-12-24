"""Verify the exact MCU header chosen for each series, including compiled HAL/LL calls."""
import argparse
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import vendor_bus
from arm_fixture import ROOT, command, need, suite
sys.path.insert(0,str(ROOT/"tools/stm32"))
import variants
import model

OVERLAYS = ["G473RET6","G483RET6","G484RET6","H750ZBT6","H753ZIT6","F401RCT6","F411RET6"]


def check_headers(parts):
    by_header={}
    for row in variants.entries():
        info=parts[row["driver"].upper()]
        selector=row["symbol"]
        need(row["header"]==selector.lower()+".h",selector)
        if selector in by_header:
            continue
        opt=SimpleNamespace(header=Path(info["cmsis"]))
        if opt.header.is_file():
            opt.header=opt.header.parent
        hd=model.header_for(opt,row["mcu"])
        need(hd.facts["sha256"]==variants.digest(variants.checked_file(opt.header/row["header"])),selector)
        by_header[selector]=row["mcu"]
    folder=Path(parts["F407"]["header"]).parent
    for part,filename in [("STM32F401RCT6","stm32f401xe.h"),("STM32F411RET6","stm32f401xe.h")]:
        try:
            model.header_for(SimpleNamespace(header=folder/filename),part)
        except ValueError as exc:
            need("CMSIS header does not match" in str(exc),str(exc))
        else:
            raise ValueError("wrong header accepted")
    print("PASS",len(by_header),"selectors and 2 mismatched headers rejected",flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local",type=Path,required=True)
    p.add_argument("--part",help="comma-separated short order codes, e.g. H753ZIT6,G473RET6")
    p.add_argument("--out",type=Path)
    p.add_argument("--jobs",type=int,default=2)
    args=p.parse_args()
    parts=json.loads(args.local.read_bytes())["parts"]
    check_headers(parts)
    rows={r["mcu"]:r for r in variants.entries()}
    def one(path,short):
        mcu="STM32"+short
        spec=rows[mcu]
        tag=spec["driver"].upper()
        language="rs" if tag=="H743" else "c"
        result=vendor_bus.one(path,tag+"_"+language,parts,mcu)
        need(result["define"]==spec["symbol"] and command("assess",path)["variant"]["cmsis"]==
             [spec["series"],spec["symbol"]],mcu)
        return result
    suite(args.part.split(",") if args.part else OVERLAYS,one,args.out,args.jobs)


if __name__=="__main__":
    main()
