"""CDC ARM builds. Synthetic nonzero identifiers only in disposable offline builds."""
import argparse
from pathlib import Path
import subprocess
from arm_fixture import build, command, ROOT, need, policy, suite
from usb_build import GRANT

SRC=ROOT/"examples/usb_cdc"

def check(path,key):
    language=key.split("_")[1]
    source="client."+language
    system=(SRC/"system.toml").read_text("utf8").replace("client.c",source)
    hw=(SRC/"hardware.toml").read_text("utf8")
    code=(SRC/source).read_text("utf8")
    if language=="c":
        code=code.replace("CDC_VID 0u","CDC_VID 0x1209u").replace("CDC_PID 0u","CDC_PID 1u")
    else:
        code=code.replace("VID: u16 = 0;","VID: u16 = 0x1209;").replace("PID: u16 = 0;","PID: u16 = 1;")
    need("0x1209" in code, "test identity absent")
    if key.endswith("_lto"):
        system=system.replace("lto = false","lto = true")
    files={source:code,"hardware.toml":hw,"system.toml":system}
    errors=0
    if key=="cdc_c":
        path.mkdir()
        for filename,body in files.items():
            (path/filename).write_text(body,"utf8")
        for wrong in [
            system.replace(GRANT,""),
            system.replace('["usb"]','["udp"]'),
            system.replace('["usb"]','["usb","usb"]'),
            policy("cdc_protected",source,GRANT,True).replace("sources =", 'libraries = ["usb"]\nsources ='),
        ]:
            (path/"system.toml").write_text(wrong,"utf8")
            command("validate",path,reject="SS329")
            errors+=1
    result=build(path,files,record=True)
    out=path/".ss/build"
    names=subprocess.check_output(["arm-none-eabi-nm",out/"firmware.elf"]).decode()
    need("ss_driver_usb_control" in names and "ss_driver_usb_write_try" in names and "ss_driver_usb_read_try" in names,"USB ABI")
    stack=(out/"firmware.bin").read_bytes()
    need("usb_device" in names or "usbd_serial" in names or b"\x07\x05\x82" in stack,"CDC class was not linked")
    if language=="c":
        need("ss_service_usb_cdc_run" in names,"C wrapper discarded")
    result.update(cdc_symbols=True,rejections=errors,external_identity="synthetic-build-only")
    return result

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(("cdc_c","cdc_rs","cdc_c_lto","cdc_rs_lto"),check,args.out)
