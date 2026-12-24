"""SDMMC1 identification and optional single-buffer IDMA data rates. Cross-build only."""
import argparse
from pathlib import Path
import re
import subprocess
from arm_fixture import build, command, need, suite
from clock_build import preview
from card_build import files_for

# Fixture, kernel, ceiling, ppm, divider, data clock (Hz), bus width
CASES={
    "reset": ("h743_dma",32000000,24000000,None,1,16000000,1),
    "pll24": ("h743_rust",48000000,24000000,1000,1,24000000,4),
    "round": ("h743_dma",100000000,25000000,100,3,16666667,4),
    "control": ("h743_dma",100000000,None,None,None,200000,4)
}

def prepare(path,key):
    path.mkdir()
    case,hz,rate,ppm,divider,data,width=CASES[key]
    files=files_for(case)
    hw=files["hardware.toml"]
    if hz!=32_000_000:
        opts=dict(confirm_ldo=True)
        if ppm:
            opts["tolerance_ppm"]=ppm
        spec=dict(cpu_hz=400000000 if hz==100000000 else 128000000,source="PLL_HSI",
                  options=opts,peripheral_hz={"SDMMC1":hz})
        plan=preview("STM32H743ZIT6",spec,"solve")
        parts=re.sub(r"(?m)^cpu_hz = .*","",hw).split("\n[",1)
        hw=parts[0]+"\n"+plan["toml"]+"\n["+parts[1]
        hw=re.sub(r'(?m)^board = ".*"$','board = "Clocked card"',hw)
    if width==4:
        pads="".join(f'PC{8+i} = "SDMMC1_D{i}"\n' for i in range(1,4))
        hw=hw.replace("[pins]\n","[pins]\n"+pads)
        hw=hw.replace('"PC8", "PC12"', '"PC8", "PC9", "PC10", "PC11", "PC12"')
        hw=hw.replace("read_blocks = 1","read_blocks = 1, bus_width = 4")
    tests=[]
    if rate:
        hw=hw.replace("idma = 1",f"idma = 1, card_hz = {rate}")
        if key=="reset":
            tests=[(f"card_hz = {rate}",f"card_hz = {bad}") for bad in (0,399999,25000001,4294967295)]
            tests.extend([("idma = 1, ",""),("idma = 1","idma = 0")])
    files["hardware.toml"]=hw
    for name,body in files.items():
        (path/name).write_text(body,"utf8")
    for old,new in tests:
        need(old in hw,"invalid test input")
        (path/"hardware.toml").write_text(hw.replace(old,new),"utf8")
        command("validate",path,reject="card_hz")
    (path/"hardware.toml").write_text(hw,"utf8")
    command("validate",path)
    rates=command("platform",path)["clocks"]
    need(rates["peripheral_hz"]["SDMMC1"]==hz and rates.get("sdmmc_data_div")==divider,rates)
    need(rates["storage_hz"]=={"SDMMC1.ID":200000,"SDMMC1.DATA":data},rates["storage_hz"])
    return files,dict(kernel_hz=hz,requested_hz=rate,divider=divider,ppm=ppm,clocks=rates["storage_hz"],
                      width=width,rejected=len(tests))

def one(path,key):
    files,extra=prepare(path,key)
    row=build(path,files,("DEVICES",[10,11],"device table mismatch"),record=key=="round")
    out=path/".ss/build"
    nm=subprocess.check_output(["arm-none-eabi-nm","-C",out/"firmware.elf"]).decode()
    if row["mode"]=="Protected":
        need(("::select_data_clock" in nm)==(key!="control"),"clock switch code not pruned or linked")
    need("ss_card_staging" in nm,"lost independent IDMA window")
    row.update(extra)
    return row

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--case",action="append",choices=CASES)
    p.add_argument("--jobs",type=int,default=2)
    p.add_argument("--prepare",action="store_true")
    args=p.parse_args()
    if args.prepare:
        need(not args.out,"--prepare does not create evidence")
    suite(args.case or list(CASES), prepare if args.prepare else one,args.out,args.jobs)
