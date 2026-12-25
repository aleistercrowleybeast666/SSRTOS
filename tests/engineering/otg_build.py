"""Embedded full-speed PHY. Compile only. Nothing connects to a USB bus."""
import argparse,json,re,subprocess,tomllib
from pathlib import Path
from arm_fixture import build,command,device_source,policy,suite,EXE,need,ROOT
import usb_build as usb

def pins(driver,internal=0):
    h7=driver=="h743"
    raw=device_source("f407" if driver=="f405" else driver)
    if driver=="f405":
        raw=raw.replace("F407VET6","F405VGT6").replace("524288","1048576")
    part=tomllib.loads(raw)["mcu"]
    request=dict(source="PLL_HSE",cpu_hz=400000000 if h7 else 168000000,hse_hz=8000000,
                 options={"confirm_ldo":True} if h7 else {"vdd_min_mv":2700},
                 peripheral_hz={"USB":48000000})
    result=subprocess.run([EXE,"studio","solve","--json"],input=json.dumps(
       dict(mcu=part,clock=request)).encode(),capture_output=True,cwd=ROOT,check=True)
    output=json.loads(result.stdout)["data"]
    mux=output["rates"]["selected"]["USB"]
    need(mux==("PLL3Q" if h7 else "PLL1Q"),"bad 48 MHz source")
    raw=re.sub(r"cpu_hz = [0-9]+\n","",raw)
    raw=re.sub('board = ".*"','board = "Offline-USB-FS"',raw)
    options=f",usb_regulator={internal}" if h7 else ""
    return raw+output["toml"]+f"""
[pins]
PA11="USB_DM"
PA12="USB_DP"

[[devices]]
name="USB"
pins=["PA11","PA12"]
settings={{init=1{options}}}
"""

def files(key):
    driver,mode,lang=key.split("_")
    source="client."+lang
    if mode=="cdc":
        src=ROOT/"examples/usb_cdc"
        system=(src/"system.toml").read_text("utf8").replace("client.c",source)
        code=(src/source).read_text("utf8")
        if lang=="rs":
            code=code.replace("VID: u16 = 0;","VID: u16 = 0x1209;").replace("PID: u16 = 0;","PID: u16 = 1;")
        else:
            code=code.replace("CDC_VID 0u","CDC_VID 0x1209u").replace("CDC_PID 0u","CDC_PID 1u")
        need("0x1209" in code,"no build fixture")
    else:
        code=usb.C if lang=="c" else usb.RUST
        system=policy("fullspeed",source,usb.GRANT,mode=="protected")
    return {"hardware.toml":pins(driver,int(mode=="cdc")),"system.toml":system,source:code}

def one(path,key):
    fixture=files(key)
    path.mkdir()
    for name,text in fixture.items():(path/name).write_text(text,"utf8")
    command("validate",path)
    negative=0
    if "_protected_" in key:
        hw=fixture["hardware.toml"]
        for old,new,why in [("PA11","PA10","pin"),("USB_DP","USB_DM","mismatch"),
            ('"PLL_HSE"','"PLL_HSI"',"SS"),*(
            [(",usb_regulator=0","","usb_regulator"),("usb_regulator=0","usb_regulator=2","usb_regulator")]
            if key.startswith("h743") else [("PLL1Q = 7","PLL1Q = 8","cannot supply USB")])]:
            need(old in hw,old)
            (path/"hardware.toml").write_text(hw.replace(old,new),"utf8")
            command("validate",path,reject=why)
            negative+=1
    result=build(path,fixture,("DEVICES",[4,5,6,7,12],"device table mismatch") if "_protected_" in key else None,record=True)
    result["rejects"]=negative
    out=path/".ss/build"
    syms=subprocess.check_output(["arm-none-eabi-nm",out/"firmware.elf"]).decode()
    if "_cdc_" in key:
        need("ss_driver_usb_read_try" in syms and "ss_driver_usb_write_try" in syms
            and ("usb_device" in syms or "usbd_serial" in syms),"missing CDC")
        result.update(cdc=True,external_identity="synthetic-build-only")
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(["f407_protected_c","h743_protected_rs","f405_standard_rs","f407_cdc_c","h743_cdc_rs"],one,p.parse_args().out,3)
