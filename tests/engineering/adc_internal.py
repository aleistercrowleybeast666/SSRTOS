"""Build raw regular scans and inspect the packed ranks, length, sample codes and common enables."""
import argparse
import struct
import subprocess
from pathlib import Path

from arm_fixture import command, policy, build, suite, need
from scan_build import C

# device, controllers in init order and ranks, one-shot DMA, Protected
CASES = {
    "c031": ("STM32C031C6T6", {1:[10,9]}, True, False),
    "c071": ("STM32C071RBT6", {1:[9,10]}, False, False),
    "g071": ("STM32G071RBT6", {1:[13,12,14]}, True, False),
    "f103": ("STM32F103C8T6", {1:[17,16]}, True, False),
    "f407": ("STM32F407VET6", {1:[17,1,18,16]}, True, True),
    "f411": ("STM32F411RET6", {1:[18]}, False, False),
    "g474": ("STM32G474RET6", {4:[18],5:[4,17],3:[17,18],1:[16,17,18]}, False, True),
    "h743": ("STM32H743ZIT6", {3:[19,17,18]}, True, True),
}
FLAGS = {"temperature": 1<<27, "vbat": 1<<28, "vrefint": 32}
SETUP = {"c031": {1:"tv"}, "c071": {1:"tv"}, "g071": {1:"tvb"}, "f103": {1:"tv"},
         "f407": {1:"tvb"}, "f411": {1:"b"}, "g474": {1:"tvb",3:"bv",4:"v",5:"tb"}, "h743": {3:"tvb"}}
NAMES = {"t":"temperature","v":"vrefint","b":"vbat"}


def verify_routes(path, key, instances, dma):
    out = path/".ss/build"
    labels = subprocess.check_output(["arm-none-eabi-nm", out/"firmware.elf"]).decode().splitlines()
    start = int(next(row.split()[0] for row in labels if row.endswith(" ss_table_IP_ROUTES")),16)-0x08000000
    data = (out/"firmware.bin").read_bytes()
    need(0 <= start and start+40*len(instances)<=len(data),key)
    checked = []
    for i, (adc, ranks) in enumerate(instances.items()):
        w = struct.unpack_from("<6I", data, start+40*i+16)
        mask = sum(1<<ch for ch in ranks)
        entries = struct.pack("<4I", w[2], w[3], w[4], w[0])
        flags = sum(FLAGS[NAMES[c]] for c in SETUP[key][adc])
        if key=="g474" and adc in (3,4,5):
            flags |= FLAGS["temperature"] | FLAGS["vbat"]
            if not flags & 32:
                flags |= 1<<30
        if key=="f411":
            flags |= 1<<29
        expected = bytes(ch | ((2 if ch==1 else 7)<<5) for ch in ranks)
        need(w[1]==mask and entries==expected.ljust(16,b"\0"),(key,adc,mask,entries,w))
        need((w[5] & 0x78000028)==flags|int(dma)<<3,(key,adc,w,flags))
        checked.append(dict(adc=adc, channels=ranks, mask=mask, internal_flags=hex(flags)))
    return checked


def one(path,key):
    part,instances,dma,protected = CASES[key]
    command("new",path,"minimal","--mcu",part)
    header = (path/"hardware.toml").read_text("utf8").split("devices =")[0].split("[pins]")[0]
    # The bench-oriented minimal template reserves only 128 KiB including
    # application slots. Use the first 256 KiB on these three >=512 KiB parts.
    if protected:
        header=header.replace("flash_bytes = 131072", "flash_bytes = 262144")
    grants, devices = [], []
    rights = '"read","dma"' if dma else '"read"'
    for adc,ranks in instances.items():
        name = "ADC"+str(adc)
        settings = ["init=1","scan=1","sample_code=2"] + [NAMES[c]+"=1" for c in SETUP[key][adc]]
        pads = ""
        if key=="f407":
            header += '\n[pins]\nPA1="ADC1_IN1"\n'
            pads = 'pins=["PA1"]\n'
        if dma:
            settings.append("dma_rx=1")
        for i,ch in enumerate(ranks):
            grants.append(f'    {{device="{name}",first={ch},last={ch},rights=[{rights}],exclusive=true}}')
            settings.append(f"rank_ch{ch}={i+1}")
        devices.append(f'[[devices]]\nname="{name}"\n{pads}settings={{'+",".join(settings)+'}\n')
    hw = header+"\n"+"\n".join(devices)
    if key=="g474":
        src="read.rs"
        code='''#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run() {
    for sensor in [HANDLE_ADC4,HANDLE_ADC5,HANDLE_ADC3,HANDLE_ADC1] {
        let Ok(ticket) = sensor.adc_scan_start(25) else {return};
        for _ in 0..24 {
            if ss::sleep(1).is_err() {return}
            if sensor.bus_poll_try(ticket).is_ok(){break}
        }
        let _ = sensor.bus_cancel(ticket);
    }
}
'''
    else:
        src="read.c"
        code = C.replace("        if (ss_driver_timer_run(SS_DEVICE_TIM3, 1u) != SS_OK) { return; }\n","")
        code = code.replace("ADC1","ADC"+str(adc)).replace("!= 6u",f"!= {2*len(ranks)}u")
    sys = policy("raw_inputs",src,",\n".join(grants),protected).replace("stack_bytes = 16384","stack_bytes = 2048")
    files = {"system.toml":sys,"hardware.toml":hw,src:code}
    for file,text in files.items():
        (path/file).write_text(text,"utf8")
    command("validate",path)
    checks = []
    if key=="f411":
        checks.extend([("vbat=1","vbat=1,temperature=1","shares a mux"),
                       ("vbat=1","vbat=1,vrefint=1","shares a mux")])
    if key=="f407":
        checks.extend([("rank_ch16=4","rank_ch16=1","consecutive"),
                       ("rank_ch16=4","rank_ch15=4","consecutive"),
                       ("rank_ch16=4","rank_ch16=4,sample_ch17=2","external ADC"),
                       ("first=18,last=18","first=19,last=19","all configured ranks")])
    if key in ("c031","f103"):
        checks.append(("temperature=1","vbat=1","supported ADC"))
    if key=="g474":
        checks.append(("vrefint=1,rank_ch18=1","temperature=1,rank_ch18=1","supported ADC"))
    for old,new,why in checks:
        file = "hardware.toml" if old in hw else "system.toml"
        need(old in files[file],old)
        (path/file).write_text(files[file].replace(old,new,1),"utf8")
        command("validate",path,reject=why)
        (path/file).write_text(files[file],"utf8")
    test = ("IP_ROUTES",[20,24,26,39],"native instance parameters mismatch") if key=="f407" else None
    r = build(path,files,test,record=bool(test))
    r.update(routes=verify_routes(path,key,instances,dma), dma=dma,rejected=len(checks))
    return r


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--jobs",type=int,default=2)
    args=parser.parse_args()
    suite(CASES,one,args.out,args.jobs)
