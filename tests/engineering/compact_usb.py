"""Build-only USB device test. No hardware, VID assignment or actual host traffic."""
import argparse
from pathlib import Path
import re
import subprocess
from arm_fixture import suite, build, need, command, policy, ROOT
from clock_build import preview
import usb_build as packets
import cdc_build
import otg_build

CASES={"rbt_hsi_c": "STM32C071RBT6", "fbp_hse_rs": "STM32C071FBP6",
       "kbt_cdc_rs":"STM32C071KBT6", "rbt_cdc_c":"STM32C071RBT6"}


def fixture(path,key):
    mcu=CASES[key]
    _,mode,lang=key.split("_")
    command("new",path,"minimal","--mcu",mcu)
    header=(path/"hardware.toml").read_text("utf8").split("devices =")[0].split("[pins]")[0]
    external=mode=="hse"
    oscillator="HSE" if external else "HSIUSB48"
    options=dict(kernels={"USB":"HSE"}) if external else {}
    request=dict(source="HSE" if external else "HSI",cpu_hz=48_000_000,
                 hse_hz=48_000_000 if external else None,peripheral_hz={"USB":48_000_000},options=options)
    solved=preview(mcu,request,"solve")
    need(solved["rates"]["selected"]["USB"]==oscillator,"USB source not resolved")
    steps=[v[:3]for v in solved["initialization"]["steps"]]
    need([0x40021058,4096,4096 if external else 0] in steps,"CCIPR2")
    need(([0x40021000,1<<22,1<<22] in steps)==(not external),"separate USB oscillator")
    src=f"client.{lang}"
    if mode=="cdc":
        template=ROOT/"examples/usb_cdc"
        system=(template/"system.toml").read_text("utf8").replace("client.c",src)
        app=(template/src).read_text("utf8")
        if lang=="rs":
            app=app.replace("VID: u16 = 0;","VID: u16 = 0x1209;").replace("PID: u16 = 0;","PID: u16 = 1;")
        else:
            app=app.replace("CDC_VID 0u","CDC_VID 0x1209u").replace("CDC_PID 0u","CDC_PID 1u")
        need("0x1209" in app,"CDC compile fixture")
    else:
        system=policy("usb_drd",src,packets.GRANT,False).replace("stack_bytes = 16384","stack_bytes = 2048")
        app=packets.C if lang=="c" else packets.RUST
    hw=re.sub(r"(?m)^cpu_hz\s*=.*$","",header)+solved["toml"]+"""
[pins]
PA11="USB_DM"
PA12="USB_DP"

[[devices]]
name="USB"
pins=["PA11","PA12"]
settings={init=1}
"""
    return {"hardware.toml":hw,"system.toml":system,src:app},oscillator


def one(path,key):
    files,osc=fixture(path,key)
    for name,v in files.items():
        (path/name).write_text(v,"utf8")
    command("validate",path)
    fail=0
    if key=="rbt_hsi_c":
        h=files["hardware.toml"]
        for bad,msg in [
            (h.replace("USB_DP","USB_DM"),"mismatch"),
            (h.replace('USB = "HSIUSB48"','USB = "HSI"'),"supply USB"),
            (h.replace("apb1_div = 1","apb1_div = 4").replace("apb2_div = 1","apb2_div = 4"),"USB"),
            (h.replace("init=1","init=1,usb_regulator=1"),"unsupported peripheral"),
        ]:
            (path/"hardware.toml").write_text(bad,"utf8")
            command("validate",path,reject=msg)
            fail+=1
    check=("DEVICES",[4,5,6,7],"device table mismatch") if key=="fbp_hse_rs" else None
    r=build(path,files,check)
    image=path/".ss/build/firmware.elf"
    symbols=subprocess.check_output(["arm-none-eabi-nm",image]).decode()
    need(all("ss_driver_usb_"+s in symbols for s in ["control","write_try","read_try"]),"USB packet ABI")
    need("otg_device" not in symbols,"unexpected OTG path")
    if "_cdc_" in key:
        need("usb_device" in symbols or "usbd_serial" in symbols,"missing CDC")
        r["identity"]="synthetic-build-only"
    r.update(clock=osc,negative=fail)
    return r


def previous(path,key):
    if key.startswith("cdc_"):
        return cdc_build.check(path,key)
    if key.startswith("usb_"):
        return packets.raw(path,key)
    return otg_build.one(path,key)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--previous",action="store_true")
    args=parser.parse_args()
    if args.previous:
        suite(["usb_standard_c","usb_protected_rs","cdc_c","f407_protected_c","h743_cdc_rs"],
              previous,args.out,3)
    else:
        suite(list(CASES),one,args.out,3)
