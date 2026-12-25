"""Cross-build clocked storage configurations. Never run or program these write-enabled fixtures."""
import argparse
import json
import subprocess
import re
import tomllib
from pathlib import Path
from arm_fixture import build, command, need, suite
from clock_build import preview
from card_build import files_for
from dual_media import generate

CASES = {
    "f407_pio": dict(cpu_hz=168000000,source="PLL_HSE",hse_hz=8000000,options={"vdd_min_mv":2700},
                     peripheral_hz={"SDIO":48000000,"USB":48000000}),
    "f407_one": dict(cpu_hz=120000000,source="PLL_HSI",options={"vdd_min_mv":2700},
                     peripheral_hz={"SDIO":40000000}),
    "h743_dma": dict(cpu_hz=400000000,source="PLL_HSI",options={"confirm_ldo":True},
                     peripheral_hz={"SDMMC1":100000000}),
    "dual_200": dict(cpu_hz=400000000,source="PLL_HSI",options={"confirm_ldo":True},
                     peripheral_hz={"SDMMC1":100000000,"QUADSPI":200000000}),
    "dual_48": dict(cpu_hz=128000000,source="PLL_HSI",peripheral_hz={"SDMMC1":48000000,"QUADSPI":48000000}),
    "dual_default": None,
}

def fixture(path,key):
    if key.startswith("dual"):
        generate(path, 8, 7)
        files={f.name:f.read_text("utf8") for f in path.iterdir() if f.suffix in (".toml",".c")}
    else:
        path.mkdir()
        files=files_for(key)
    specification=CASES[key]
    hw=files["hardware.toml"]
    if specification:
        mcu=tomllib.loads(hw)["mcu"]
        plan=preview(mcu,specification,"solve")
        hw=re.sub(r"(?m)^cpu_hz\s*=.*$","",hw)
        if key.startswith("dual"):
            hw=hw.replace("flash_bytes = 131072","flash_bytes = 262144")
        parts=hw.split("\n[",1)
        hw=parts[0]+"\n"+plan["toml"]+"\n["+parts[1]
        hw=re.sub(r'(?m)^board = ".*"$','board = "Clocked storage"',hw)
        if key=="f407_one":
            # Keep ordinary device dispatch when a block controller shares the image.
            hw=hw.replace("[pins]",'[pins]\nPA2="USART2_TX"\nPA3="USART2_RX"')
            hw += '\n[[devices]]\nname="USART2"\npins=["PA2","PA3"]\nsettings={init=1,baud=115200}\n'
            files["system.toml"]=files["system.toml"].replace("permissions = [", 'permissions = [{device="USART2",rights=["read","write"],exclusive=true}, ')
        files["hardware.toml"]=hw
    for name,text in files.items():
        (path/name).write_text(text,"utf8")
    command("validate",path)
    rates=command("platform",path)["clocks"]
    port="SDIO" if key.startswith("f407") else "SDMMC1"
    inputs=specification["peripheral_hz"] if specification else {"SDMMC1":32000000,"QUADSPI":64000000}
    for n,hz in inputs.items():
        if n!="USB":
            need(rates["peripheral_hz"][n]==hz,(n,rates["peripheral_hz"]))
    khz=inputs[port]
    if port=="SDIO":
        clock=(khz+255)//256
        target={port+".ID":clock,port+".DATA":clock}
    else:
        target={port+".ID":200000,port+".DATA":200000}
    if "QUADSPI" in inputs:
        target["QUADSPI.SCK"]=1000000
    need(rates["storage_hz"]==target,(key,rates["storage_hz"],target))
    editor=command("editor",path)
    need(editor["rates"]==rates,"editor clock disagreement")
    print("CLOCK",key,rates["storage_hz"],flush=True)
    return files,rates

def one(path,key):
    files,r=fixture(path,key)
    mutation=("CLOCK_STEPS",[0,8,12],"clock table differs") if key in ("dual_48","f407_one") else None
    record=build(path,files,mutation,record=key=="dual_200")
    out=path/".ss/build"
    img=json.loads((out/"image.json").read_bytes())
    nm=subprocess.check_output(["arm-none-eabi-nm","-C",out/"firmware.elf"]).decode()
    nr=img["flash"]["headroom_before_partitions"]
    if record["mode"]=="Protected":
        need("::sd_command" not in nm and "::qspi_identify" not in nm, "raw path retained")
        need("::storage_call" in nm and "::Manager<_>::execute" not in nm, "storage dispatch retention")
        if key=="dual_default":
            need(tomllib.loads(files["hardware.toml"])["flash_bytes"]==131072,"widened original region")
        print("MARGIN",key,nr,flush=True)
    record.update(flash_before_apps=nr,mixed=key=="f407_one")
    record.update(cpu_hz=r["cpu_hz"],kernel_inputs=r["peripheral_hz"],outputs=r["storage_hz"])
    return record

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--case",action="append",choices=CASES)
    args=parser.parse_args()
    suite(args.case or list(CASES),one,args.out,args.jobs)
