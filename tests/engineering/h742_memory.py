"""Reduced H742 memory and full H743 differential. No probes or media."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from arm_fixture import build, command, need, suite
import frames_build
import raster_build
import card_build
from port_import import compile_sources


def generated(local):
    if not local:
        return
    sources=json.loads(local.read_bytes())
    with TemporaryDirectory(prefix="ss-h742-") as temp:
        work=Path(temp)
        root=Path(sources["parts"]["H743"]["header"]).parent
        for model in ("STM32H742ZIT6","STM32H743ZIT6"):
            small=model.startswith("STM32H742")
            v=command("stm32","generate","--db",sources["mx"],"--mcu",model,"--header",root,
                      "--select","USART2,SPI1,I2C1,ADC1,TIM5","--out",work/model)
            folder=Path(v["folder"])
            data=json.loads((folder/"model.json").read_bytes())
            regions={b["name"]:b["size"]//1024 for b in data["memory"]}
            need(regions==dict(Main=384 if small else 512,DTCM=128,ITCM=64,
                               SRAM1=32 if small else 128,SRAM2=16 if small else 128,SRAM4=64,
                               **({} if small else {"SRAM3":32})),regions)
            compile_sources(folder,work)
            print("PASS",model,"generated memory",regions,flush=True)


def one(path, key):
    if key=="raster":
        files=raster_build.fixture("standard_rs")
    elif key=="card":
        files=card_build.files_for("h743_rust")
    else:
        files=frames_build.inputs(path,"h743_mixed")[0]
    text=files["hardware.toml"].replace("STM32H743","STM32H742")
    need("ram_bytes = 524288" in text and "STM32H742" in text,"fixture drift")
    path.mkdir()
    for k,f in files.items():
        (path/k).write_text(text if k=="hardware.toml" else f,"utf8")
    command("validate",path,reject="ram_bytes")
    files["hardware.toml"]=text.replace("ram_bytes = 524288","ram_bytes = 393216")
    result=build(path,files)
    out=path/".ss/build"
    calls=json.loads((out/"commands.json").read_bytes())
    feature='feature="axi-384"'
    need(any(feature in cmd for cmd in calls),"missing AXI guard")
    layout=command("assess",path)
    if layout["mode"]=="Protected":
        need(layout["memory_limits"]["ram_limit"]==393216,"bad physical RAM limit")
    img=json.loads((out/"image.json").read_bytes())
    s={k:v["bytes"]for k in ("burst_staging","frame_staging","bdma_staging","card_idma","raster")
       if (v:=img[k])}
    need({"mixed":"bdma_staging","card":"card_idma","raster":"raster"}[key] in s,s)
    log=out/"commands.json"
    data=log.read_bytes()
    try:
        log.write_text(json.dumps([[arg for arg in cmd if arg!=feature] for cmd in calls]),"utf8")
        command("verify",path,reject="SS4")
    finally:
        log.write_bytes(data)
    result.update(buffers=s,over_capacity_rejected=True,missing_flag_rejected=True)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local",type=Path)
    p.add_argument("--out",type=Path)
    p.add_argument("--jobs",type=int,default=2)
    args=p.parse_args()
    generated(args.local)
    suite(["raster","mixed","card"],one,args.out,args.jobs)
