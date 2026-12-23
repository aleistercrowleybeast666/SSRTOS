"""Offline card adapter integration. Only local pinned FatFs sources and a host RAM image."""
from pathlib import Path
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
import json
import subprocess
import sys
import tomllib
import shutil
from arm_fixture import command, suite, build, ROOT, need
from port_baseline import sha

CASES=("f407_standard_ro","f407_protected_rw","h743_protected_ro","h743_standard_rw")
CHIPS={"f407":"STM32F407VET6", "h743":"STM32H743ZIT6"}

def spec(key,source):
    board,mode,access=key.split("_")
    return ["dual_storage","--mcu",CHIPS[board],"--fatfs",source,"--card-first","8","--card-count","256",
            *(["--card-idma"] if board=="h743" else []),*(["--card-standard"] if mode=="standard" else []),
            *(["--card-write"] if access=="rw" else [])]

def generate(path,key,source):
    options=spec(key,source)
    preview=command("new",path,*options,"--preview")
    need(not path.exists(),"preview created a project")
    result=command("new",path,*options,"--review",preview["review"])
    manifest=json.loads((path/"fatfs-origin.json").read_bytes())
    need(preview["fatfs"]==manifest==result["fatfs"] and not manifest["formats_media"] and
         manifest["hardware"]=="UNKNOWN" and manifest["writable"]==key.endswith("_rw"),"wrong preview")
    for file,digest in manifest["source"]["sha256"].items():
        need(sha(path/file)==digest,"imported module changed")
    return manifest

def negative(path,source):
    options=spec("h743_protected_ro",source)
    for orig,value,why in (("256","127","SS653"),("8","4294967295","SS653"),
                           ("STM32H743ZIT6","STM32F407VET6","SS653"),
                           ("dual_storage","minimal","SS653")):
        changed=options.copy()
        changed[changed.index(orig)]=value
        command("new",path,*changed,reject=why)
    command("new",path,"dual_storage","--card-write",reject="SS653")
    command("new",path,*options,"--review","0"*64,reject="SS617")
    command("new",path,*options,"--ioc","not-present.ioc",reject="SS653")
    bad=path.parent/"mismatch"
    bad.mkdir()
    (bad/"ff.c").write_bytes((source/"ff.c").read_bytes()+b"\n")
    command("new",path,*spec("h743_protected_ro",bad),reject="SS654")
    need(not path.exists(),"rejected starter touched destination")
    return 8

def firmware(path,key,source):
    failures=negative(path,source) if key=="h743_protected_ro" else 0
    info=generate(path,key,source)
    system=tomllib.loads((path/"system.toml").read_text("utf8"))
    owner=next(a for a in system["apps"] if a["name"]=="card")
    grant,=owner["permissions"]
    need(grant["exclusive"] and grant["first"]==8 and grant["last"]==263 and
         ("write" in grant["rights"])==info["writable"],"wrong grant")
    report=build(path,{"card.c":(path/"card.c").read_text("utf8")},record=key=="h743_protected_ro")
    report["inputs"]={x.name:sha(x) for x in sorted(path.iterdir()) if x.suffix in (".toml",".c",".h",".json")}
    members=list((path/".ss/build").rglob("*.elf"))
    symbols=set()
    for elf in members:
        text=subprocess.check_output(["arm-none-eabi-nm",elf]).decode()
        symbols.update(line.split()[-1] for line in text.splitlines() if line.strip())
    need({"f_mount","disk_read","ss_driver_media_try"}.issubset(symbols) and "f_mkfs" not in symbols
         and ("f_write" in symbols)==info["writable"],(key,"file API mismatch",
              sorted(s for s in symbols if s.startswith(("f_","disk_","ss_driver_media")))))
    report.update(imported=info,rejected=failures,format_linked=False)
    return report

def host(path,key,source):
    info=generate(path,key,source)
    hdr=('#include "ss_media.h"\n#include "ss_store.h"\n#define SS_STORAGE_DEVICE 9u\n'
         '#define SS_STORAGE_CARD_FIRST 8u\n#define SS_STORAGE_CARD_COUNT 256u\n'
         '#define SS_STORAGE_TIMEOUT_TICKS 10000u\n#define SS_STORAGE_CARD_TICK_HZ 1000u\n'
         '#define SS_STORAGE_CARD_WINDOW_END 480u\n'
         f'#define SS_STORAGE_CARD_MAX_BLOCKS {info["max_blocks"]}u\n'
         f'#define SS_STORAGE_WRITABLE {int(info["writable"])}u\n'
         f'#define SS_STORAGE_CONTROLLER_{info["controller"]} 1\n')
    (path/"ss_services.h").write_text(hdr,encoding="ascii")
    totals=[]
    for opt in ("-O0","-O2"):
        objects=[]
        for file in (path/"ff.c",path/"ss_fatfs.c",ROOT/"tests/engineering/fat_card_host.c"):
            out=path/(file.stem+".o")
            extra=[] if file.name=="ff.c" else ["-Wall","-Wextra","-Wpedantic","-Werror","-Wconversion"]
            subprocess.run(["gcc",opt,"-std=c11",*extra,"-I",path,"-I",ROOT/"sdk/c/include",
                            "-c",file,"-o",out],check=True,timeout=30)
            objects.append(out)
        binary=path/"fixture.exe"
        subprocess.run(["gcc",*objects,"-o",binary],check=True,timeout=30)
        output=subprocess.check_output([binary],timeout=15).decode().strip()
        print(key,opt,output,flush=True)
        totals.append(json.loads(output))
    need(totals[0]==totals[1],"optimization-dependent result")
    return totals[0]

if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--host",action="store_true")
    p.add_argument("--source",type=Path,required=True)
    opts=p.parse_args()
    source=opts.source.resolve()
    if opts.host:
        with TemporaryDirectory(prefix="host-fat-") as t, ThreadPoolExecutor(max_workers=2) as pool:
            rows=dict(zip(CASES,pool.map(lambda key:host(Path(t)/key,key,source),CASES)))
        if opts.out:
            with opts.out.open("x",encoding="utf8",newline="\n") as f:
                json.dump(dict(scope="FatFs R0.12c host RAM fixture only, -O0 and -O2",hardware="UNKNOWN",
                   driver=sha(ROOT/"community/storage/ss_fat_card.c"),fixture=sha(ROOT/"tests/engineering/fat_card_host.c"),
                   upstream=sha(source/"ff.c"),results=rows),f,sort_keys=True,indent=2)
                f.write("\n")
    else:
        suite(CASES,lambda path,key:firmware(path,key,source),opts.out,3)
