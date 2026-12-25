"""Check the variant-only IP and DMA overlays from both the IOC and CMSIS paths."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from arm_fixture import command, need, ROOT, sha
from port_import import compile_sources


def check(root,local):
    board=ROOT/"tests/host/fixtures/f411-spi.ioc"
    info=command("assess",board,"--enable","SPI5")
    for k in ("standard","protected"):
        need(info[k]["starter"]["status"]=="PASS",info[k])
    need(info["protected_evidence"]["status"]=="UNKNOWN","unexpected guarantee")
    d=info["devices"][0]
    need(d["name"]=="SPI5" and [d["settings"]["dma_"+x+"_slot"]for x in ("rx","tx")]==[14,15],"DMA route")
    bad=root/"bad.ioc"
    bad.write_text(board.read_text("utf8").replace("DMA_CHANNEL_7","DMA_CHANNEL_4"),"utf8")
    negative=command("assess",bad,"--enable","SPI5")
    need(all(negative[k]["starter"]["status"]=="FAIL" for k in ("standard","protected")),"bad selector accepted")
    hw=local["parts"]["F407"]
    evidence={}
    for code,header,ports in [("F401VCT6","stm32f401xc.h",["SPI4"]),("F401VET6","stm32f401xe.h",["SPI4"]),
                              ("F411CEU6","stm32f411xe.h",["SPI4","SPI5"])]:
        part="STM32"+code
        inputs=("--ioc",board) if code=="F411CEU6" else ("--mcu",part)
        source=Path(hw["cmsis"])/header
        result=command("stm32","generate",*inputs,"--header",source,"--hal",hw["hal"],
                       "--db",local["mx"],"--out",root/code,"--select",",".join(ports))
        folder=Path(result["folder"])
        data=json.loads((folder/"model.json").read_bytes())
        compile_sources(folder,root)
        checks={k:data["devices"][k]["route"] for k in ports}
        for key,route in checks.items():
            need(route and route["irq"]==80+int(key[-1]) and route["ip"]=="spi1","missing overlay")
        evidence[part]=dict(checked=checks,header=sha(source),generated=sha(folder/"model.json"))
    return dict(scope="local input comparison, ARM Rust libraries and C headers only",hardware="UNKNOWN",
                variants=evidence,source_ioc=sha(board),device=d,bad_channel="rejected",protected_guarantee="UNKNOWN")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local",type=Path,required=True)
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    with TemporaryDirectory(prefix="ss-f4-registers-")as d:
        results=check(Path(d),json.loads(a.local.read_bytes()))
    if a.out:
        with a.out.open("x",encoding="utf8",newline="\n")as out:
            json.dump(results,out,indent=2,sort_keys=True)
            out.write("\n")
    print("PASS F401 and F411 extra register maps, generated C and Rust, SPI5 IOC with exact streams")
