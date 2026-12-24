"""Check the continuous SRAM view and the actual small Protected link. No board I/O."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import struct
import subprocess
from arm_fixture import EXE, ROOT, build, command, need, suite
from port_import import compile_sources
from budget_binding import check_binding
from variant_build import PARTS


def inspect(local):
    if not local:
        return
    src=json.loads(local.read_bytes())
    inc=Path(src["parts"]["G474"]["header"]).parent
    with TemporaryDirectory(prefix="ss-g4-memory-") as tmp:
        work=Path(tmp)
        for part in ("STM32G431RBT6","STM32G441KBU6"):
            r=command("stm32","generate","--db",src["mx"],"--mcu",part,"--header",inc,
                      "--select","USART2,SPI1,I2C1,TIM2","--out",work/part)
            code=Path(r["folder"])
            m,=json.loads((code/"model.json").read_bytes())["memory"]
            need(m["address"]==0x20000000 and m["size"]==32768 and m["link"] and m["dma12"]
                 and m["ccm_alias"]==0x20005800 and m["ccm_direct_excluded"]==0x10000000
                 and m["ccm_bytes"]==10240,m)
            need("ORIGIN = 0x20000000, LENGTH = 32768" in (code/"memory.ld").read_text("utf8"),"alias length")
            compile_sources(code,work)
            print("PASS",part,"CCM alias and generated bindings",flush=True)


def one(path,key):
    label,part=key.split("_")
    size=PARTS[part]["flash_bytes"]
    small=label=="small"
    if small:
        ioc=path.with_suffix(".ioc")
        ioc.write_text(f"Mcu.CPN={part}\nMcu.Package={PARTS[part]['package']}\n","utf8")
        stock=command("assess",ioc)["protected"]["starter"]
        need(stock["template"]=="protected_small",stock)
        if size==32768:
            need(stock["status"]=="FAIL" and "32 KiB" in stock["reason"],stock)
            command("new",path,"protected_small","--mcu",part,reject="32 KiB")
            command("new",path,"protected_small","--ioc",ioc,reject="32 KiB")
            # Retain the real linker error in addition to the new template guard.
            path.mkdir()
            for f in (ROOT/"examples/protected_small").iterdir():
                if f.suffix not in (".c",".toml"):
                    continue
                s=f.read_text("utf8")
                if f.name=="hardware.toml":
                    s=s.replace("STM32G431RBT6",part).replace("LQFP64",PARTS[part]["package"])
                    s=s.replace("flash_bytes = 131072","flash_bytes = 32768")
                (path/f.name).write_text(s,"utf8")
            trial=subprocess.run([EXE,"build",path,"--json"],capture_output=True,timeout=400)
            r=json.loads(trial.stdout)
            need(trial.returncode and r["code"]=="SS503" and r["diagnostic"]["field"]=="flash_bytes",str(r)[:400])
            print("EXPECTED SS503",part,"insufficient Flash for this template",flush=True)
            return dict(mcu=part,mode="Protected",hardware="UNKNOWN",artifact="FAIL",expected_rejection=True,
                        diagnostic="SS503",field="flash_bytes",layout=r["diagnostic"]["layout"])
        need(stock["status"]=="PASS",stock)
        command("new",path,"protected_small","--ioc",ioc)
    else:
        command("new",path,{"control":"control_loop","cdc":"usb_cdc"}[label],"--mcu",part)
    raw={p.name:p.read_text("utf8") for p in path.iterdir() if p.suffix in (".toml",".c",".rs")}
    result=build(path,raw)
    out=path/".ss/build"
    img=json.loads((out/"image.json").read_bytes())
    need(img["ram"]["capacity"]==32768 and img["ram"]["base"]==0x20000000,"wrong main capacity")
    stack,=struct.unpack_from("<I",(out/"firmware.bin").read_bytes(),0)
    need(0x20000000<stack<=0x20008000,"stack outside SRAM")
    result.update(initial_sp=stack,kernel_headroom=img["ram"]["kernel_headroom"],
                  flash_before_apps=img["flash"]["headroom_before_partitions"])
    if small:
        need(stack==0x20007000 and img["ram"]["application_partitions"]==4096 and
             img["ram"]["msp"]==16384 and result["theorem_count"]>0,"wrong MPU or exception stack")
        result.update(check_binding(path,"TIM2"))
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local",type=Path)
    p.add_argument("--out",type=Path)
    p.add_argument("--cases",nargs="+")
    p.add_argument("--jobs",type=int,default=2)
    args=p.parse_args()
    inspect(args.local)
    suite(args.cases or ["small_STM32G431K6T6","small_STM32G431K8T6","small_STM32G441RBT6",
                         "control_STM32G431K6T6","cdc_STM32G431K6T6"],one,args.out,args.jobs)
