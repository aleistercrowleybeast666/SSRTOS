"""Build raw USB endpoint owners on ARM and test rejection. No host/target cable."""
import argparse
from pathlib import Path
from arm_fixture import build, command, device_source, policy, suite

GRANT = '  {device="USB",rights=["read","write"],first=0,last=0,exclusive=true}'
C = """#include "ss_driver.h"
#include "ss_config.h"

void Client_Run(void)
{
    uint32_t status;
    SsDriverPacket packet;
    if (ss_driver_usb_control(SS_DEVICE_USB, SS_USB_ATTACH, 0u, &status) != SS_OK) { return; }
    if (ss_driver_usb_control(SS_DEVICE_USB, SS_USB_POLL, 0u, &status) == SS_OK
        && (status & SS_USB_SETUP) != 0u
        && ss_driver_usb_read_try(SS_DEVICE_USB, 0u, 8u, &packet) == SS_OK)
    {
        packet.length = 0u;
        (void)ss_driver_usb_write_try(SS_DEVICE_USB, 0x80u, &packet);
    }
    (void)ss_driver_usb_control(SS_DEVICE_USB, SS_USB_DETACH, 0u, &status);
}
"""
RUST = """#![no_std]
use ss::driver::{Device,UsbCommand};

#[no_mangle]
pub extern "C" fn Client_Run() {
    let d=Device(0);
    if d.usb_control(UsbCommand::Attach,0).is_err(){return}
    if d.usb_control(UsbCommand::Poll,0).is_ok() {
        if let Ok(data)=d.usb_read_try(2,64) {let _=d.usb_write_try(0x82,data.bytes());}
    }
    let _=d.usb_control(UsbCommand::Detach,0);
}
"""

def hardware():
    return device_source("g474")+"""
[pins]
PA11="USB_DM"
PA12="USB_DP"

[[devices]]
name="USB"
pins=["PA11","PA12"]
settings={init=1}
"""

def raw(path,key):
    source = "client.rs" if key.endswith("_rs") else "client.c"
    system=policy(key,source,GRANT,"protected" in key)
    hw=hardware()
    failures=0
    if key=="usb_standard_c":
        path.mkdir()
        for name,body,reason in [
            ("system", system.replace(GRANT,""), "SS208"),
            ("system", system.replace("exclusive=true","exclusive=false"), "SS316"),
            ("system", system.replace('"read","write"','"read"'),"SS316"),
            ("system", system.replace("last=0","last=2"),"SS316"),
            ("system", system.replace("enforce_permissions = true","enforce_permissions = false"),"SS208"),
            ("hardware",hw.replace(',"PA12"',''),"SS2"),
            ("hardware",hw.replace("USB_DP","USB_DM"),"SS2"),
            ("hardware",hw.replace("init=1","init=1,external=1"),"SS208"),
            ("hardware",hw.replace('name="USB"','name="USB"\ndma="DMA1_Channel1"'),"SS208"),
        ]:
            for f,s in [("system",system),("hardware",hw)]:
                (path/(f+".toml")).write_text(body if name==f else s,encoding="utf8")
            (path/source).write_text(C,encoding="utf8")
            command("validate",path,reject=reason)
            failures+=1
    result = build(path,{"hardware.toml":hw,"system.toml":system,source:C if source.endswith(".c") else RUST},record=True)
    result["rejections"]=failures
    return result

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(("usb_standard_c","usb_protected_c","usb_standard_rs","usb_protected_rs"),raw,args.out)
