"""Offline SDMMC2, per-controller DMA and read-only legacy regression. Never flash these fixtures."""
import argparse
import json
import re
import subprocess
from pathlib import Path
from arm_fixture import build, command, need, suite
from card_build import C, files_for
from clock_build import preview
from dual_media import TWIN, native, device_schedule, check_timing

CASES = ("rust_second","one_bit","pair","pair_reverse","legacy","fat")
SINGLE = dict(PC8="PB14", PC12="PD6", PD2="PD7")
WIDE = dict(PB15="D1",PG11="D2",PB4="D3")

def secondary(data):
    for a,b in {"SDMMC1":"SDMMC2",**SINGLE}.items():
        data=data.replace(a,b)
    return data

def setup(path,key,local=None):
    if key=="legacy":
        base=TWIN.parent/"sd_read"
        hw=files_for("h743_one")["hardware.toml"]
        files={name:(base/name).read_text("utf8").replace("SDIO","SDMMC2") for name in ("system.toml","card.c")}
        files["hardware.toml"]=secondary(hw)
        return files
    if key=="fat":
        from fat_card import spec
        command("new",path,*spec("f407_standard_ro",local),"--card-sdmmc2",reject="SS653")
        options=[*spec("h743_protected_ro",local),"--card-wide","--card-sdmmc2"]
        plan=command("new",path,*options,"--preview")
        command("new",path,*options,"--review",plan["review"])
        need(plan["fatfs"]["controller"]=="SDMMC2" and plan["fatfs"]["bus_width"]==4 and
             not plan["fatfs"]["writable"] and plan["fatfs"]["idma"],"unexpected FatFs grant")
        return {name:(path/name).read_text("utf8") for name in ("hardware.toml","system.toml","card.c")}
    if key=="rust_second" or key=="one_bit":
        files={n:secondary(body) for n,body in files_for("h743_rust" if key=="rust_second" else "h743_pio").items()}
        if key=="rust_second":
            files["hardware.toml"]=files["hardware.toml"].replace("idma = 1","idma = 1, card_hz = 8000000")
        return files
    plan=preview("STM32H743ZIT6",dict(cpu_hz=128000000, source="PLL_HSI", options=dict(confirm_ldo=True),
                                     peripheral_hz={"SDMMC1":48000000, "SDMMC2":48000000}),"solve")
    files=files_for("h743_dma")
    head,first=files["hardware.toml"].split("[pins]\n")
    pads,dev=first.split("[[devices]]")
    head=re.sub(r"(?m)^cpu_hz = .*","",head).replace("2097152","262144")
    pads+=secondary(pads)+"".join(f'{p} = "SDMMC2_{signal}"\n' for p,signal in WIDE.items())
    second=secondary(dev).replace('"PB14",','"PB14", "PB15", "PG11", "PB4",')
    second=second.replace("max_blocks = 4, idma = 1",
                          "max_blocks = 2, bus_width = 4, idma = 1, card_hz = 8000000")
    if key=="pair":
        dev=dev.replace("idma = 1","idma = 1, card_hz = 24000000")
    else:
        dev=dev.replace("max_blocks = 4, idma = 1","max_blocks = 1")
    devices=[dev,second] if key=="pair" else [second,dev]
    files["hardware.toml"]=head+plan["toml"]+"\n[pins]\n"+pads+"".join("[[devices]]"+d for d in devices)
    system=device_schedule((TWIN/"system.toml").read_text("utf8"),two_devices=True)
    check_timing(system,two_devices=True)
    system=native(system,"samples","card","SDMMC1",8,15,True)
    system=native(system,"journal","audit","SDMMC2",32,35,True)
    files["system.toml"]=system.replace('rt_class = "SoftRt"\nflash_bytes = 8192',
                                        'rt_class = "SoftRt"\nflash_bytes = 16384')
    files["audit.c"]=C.replace("Card_Run","Audit_Run").replace("8u, count","32u, count")
    return files

def run(path,key,local,only):
    files=setup(path,key,local)
    path.mkdir(exist_ok=True)
    for name,body in files.items():
        (path/name).write_text(body,encoding="utf8",newline="\n")
    command("validate",path)
    rates=command("platform",path)["clocks"]
    outputs=rates["storage_hz"]
    pair=key.startswith("pair")
    expected={"SDMMC2.ID":200000,"SDMMC2.DATA":8000000 if pair or key=="rust_second" else 200000}
    if pair:
        expected.update({"SDMMC1.ID":200000,"SDMMC1.DATA":24000000 if key=="pair" else 200000})
    need(outputs==expected,(key,expected,outputs))
    failures=0
    if key=="pair":
        for file,before,after,reason in [
            ("hardware.toml","PG11 = \"SDMMC2_D2\"","PG11 = \"SDMMC2_D1\"","alternate-function mismatch"),
            ("hardware.toml","bus_width = 4","bus_width = 1","pin set"),
            ("hardware.toml","idma = 1, card_hz = 8000000","idma = 0, card_hz = 8000000","card_hz"),
            ("system.toml",'device = "SDMMC2"','device = "SDMMC1"',"two named SDMMC storage owners"),
        ]:
            need(before in files[file],before)
            (path/file).write_text(files[file].replace(before,after,1),"utf8")
            command("validate",path,reject=reason)
            (path/file).write_text(files[file],"utf8")
            failures+=1
        small=files["hardware.toml"].replace("STM32H743ZIT6","STM32H743VIT6").replace("LQFP144","LQFP100")
        (path/"hardware.toml").write_text(small,"utf8")
        command("validate",path,reject="pad is reserved or unavailable")
        failures+=1
        (path/"hardware.toml").write_text(small.replace("PG11","PB3"),"utf8")
        command("validate",path)
        (path/"hardware.toml").write_text(files["hardware.toml"],"utf8")
    if only:
        print("PASS setup",key,outputs,flush=True)
        return {}
    changes=[0,8,9,10]
    if pair:
        changes.extend(i+16 for i in changes.copy())
    expected_errors={i:(("device table mismatch","invalid device kind") if i%16==0 else ("device table mismatch",)) for i in changes}
    report=build(path,files,("DEVICES",changes,expected_errors),record=key=="pair")
    out=path/".ss/build"
    nm=subprocess.check_output(["arm-none-eabi-nm","-S",out/"firmware.elf"]).decode()
    windows={}
    for name,size in [("ss_card_staging",2048 if key=="pair" else 0),
                      ("ss_card2_staging",2048 if key=="fat" else 1024 if key=="rust_second" or pair else 0)]:
        rows=[line.split() for line in nm.splitlines() if line.endswith(" "+name)]
        need(len(rows)==int(bool(size)),(key,name,rows))
        if size:
            addr,span=(int(v,16) for v in rows[0][:2])
            need(span==size and 0x24000000<=addr<=0x24080000-span and addr%32==0,rows)
            windows[name]=dict(address=addr,bytes=span)
    if len(windows)==2:
        a,b=sorted(windows.values(),key=lambda w:w["address"])
        need(a["address"]+a["bytes"]<=b["address"],windows)
    if key=="fat":
        from port_baseline import sha
        report["inputs"]={x.name:sha(x) for x in sorted(path.iterdir()) if x.suffix in (".toml",".c",".h",".json")}
        report["imported"]=json.loads((path/"fatfs-origin.json").read_bytes())
        failures+=1
    report.update(clocks=outputs,windows=windows,config_rejected=failures)
    return report

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--case",action="append",choices=CASES)
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--fatfs",type=Path,help="Optional local CubeH7 1.12.1 FatFs/src")
    parser.add_argument("--prepare",action="store_true")
    args=parser.parse_args()
    cases=args.case or [k for k in CASES if k!="fat" or args.fatfs]
    need("fat" not in cases or args.fatfs,"provide --fatfs")
    need(not (args.out and args.prepare),"prepare mode does not produce evidence")
    suite(cases,lambda path,key:run(path,key,args.fatfs,args.prepare),args.out,args.jobs)
