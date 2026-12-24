"""Exercise typed Standard bus wrappers against the user's local STM32Cube packages."""
import argparse
import json
from pathlib import Path
import subprocess
import re

from arm_fixture import build, command, need, policy, suite

PARTS={"F103":"F103CBT6","F407":"F407VET6","G474":"G474RET6","H743":"H743ZIT6",
       "C031":"C031C6T6","C071":"C071RBT6","G071":"G071RBT6"}


def fixture(path,tag,language,order=None):
    mcu=order or "STM32"+PARTS[tag]
    command("new",path,"minimal","--mcu",mcu)
    hw=(path/"hardware.toml").read_text("utf8").split("devices =")[0].split("[pins]")[0]
    buses={"SPI1":("HAL","PB0 PB1 PA5 PA6 PA7","CS CS1 SCK MISO MOSI","mode=2,divider=32"),
           "I2C1":("HAL","PB8 PB9" if tag=="G474" else "PB6 PB7","SCL SDA","speed_hz=100000,rise_ns=240")}
    if tag!="C031":
        buses.update(SPI2=("LL","PB12 PB13 PB14 PB15","CS SCK MISO MOSI","mode=3,divider=64"))
    if tag not in ("C031","G474") and not (order and order[5:9] in ("F401","F411")):
        buses["I2C2"]=("HAL" if tag.startswith("F") else "LL","PB10 PB11","SCL SDA","speed_hz=400000,rise_ns=180")
    cfg=[]
    calls=[]
    hw+="\n[pins]\n"
    rust=language=="rs"
    for name,(_,pins,signals,settings) in buses.items():
        for pad,role in zip(pins.split(),signals.split(),strict=True):
            hw+=f'{pad}="{name}_{role}"\n'
        cfg.append(f'[[devices]]\nname="{name}"\npins={json.dumps(pins.split())}\nsettings={{init=1,{settings}}}\n')
        if name.startswith("SPI"):
            for cs in range(signals.count("CS")):
                if rust:
                    calls.extend([f'let _=HANDLE_{name}.spi_byte({cs},0x56);',
                                  f'let _=HANDLE_{name}.spi_word({cs},0x3456);'])
                else:
                    calls.extend([f'(void)ss_driver_spi_transfer(SS_DEVICE_{name},{cs}u,0x56u,&value);',
                                  f'(void)ss_driver_spi_transfer_word(SS_DEVICE_{name},{cs}u,0x3456u,&value);'])
        else:
            if rust:
                calls.extend([f'let _=HANDLE_{name}.read_register(0x52,7);',
                              f'let _=HANDLE_{name}.write_register(0x52,7,0x56);'])
            else:
                calls.extend([f'(void)ss_driver_i2c_read(SS_DEVICE_{name},0x52u,7u,&value);',
                              f'(void)ss_driver_i2c_write(SS_DEVICE_{name},0x52u,7u,0x56u);'])
    name="client."+language
    hw+="\n".join(cfg)
    body='\n    '.join(calls)
    stub=('#![no_std]\ninclude!(env!("SS_APP_CONFIG"));\n#[no_mangle]\npub extern "C" fn Client_Run() {\n    '
          if rust else '#include "ss_config.h"\n#include "ss_driver.h"\n\nvoid Client_Run(void)\n{\n    uint32_t value = 0u;\n    ')
    (path/name).write_text(stub+body+"\n}\n","utf8")
    (path/"hardware.toml").write_text(hw,"utf8")
    sy=policy("vendor_bus",name,"",False).replace("stack_bytes = 16384","stack_bytes = 4096")
    (path/"system.toml").write_text(sy,"utf8")
    command("validate",path)
    return {name:v[0] for name,v in buses.items()}


def one(path,key,part,order=None):
    tag,language=key.split("_")
    inputs=part[tag]
    choices=fixture(path,tag,language,order)
    cmd=("vendor",path,"--owner","client","--select",",".join(k+"="+v for k,v in choices.items()),
         "--hal",inputs["hal"],"--header",inputs["cmsis"],"--core",inputs["core"])
    plan=command(*cmd)
    need(not (path/"drivers/stm32").exists(),"preview copied sources")
    command(*cmd,"--apply","--review",plan["review"])
    hw=path/"hardware.toml"
    raw=hw.read_text("utf8")
    # Refuse special modes and explicit requests for an asynchronous service.
    rejected=0
    for setting in ("data_bits = 16","half_duplex = 1","stepped = 1"):
        changed=re.sub(r"(divider\s*=\s*32)",r"\1, "+setting,raw,count=1)
        if "divider = 32\n" in raw:
            changed=raw.replace("divider = 32\n","divider = 32\n"+setting+"\n",1)
        need(changed!=raw,"test did not change settings")
        hw.write_text(changed,"utf8")
        command("validate",path,reject="SS223")
        rejected+=1
    if tag=="H743":
        for source in ("100000","400000"):
            changed=re.sub(r"speed_hz\s*=\s*"+source+r"\b","speed_hz = 1000000",raw,count=1)
            need(changed!=raw,"test did not change I2C speed")
            hw.write_text(re.sub(r"rise_ns\s*=\s*\d+","rise_ns = 120",changed),"utf8")
            command("validate",path,reject="Fast-mode Plus")
            rejected+=1
    hw.write_text(raw,"utf8")
    report=build(path,{})
    out=path/".ss/build"
    v=json.loads((out/"vendor.json").read_bytes())
    routes={r["controller"]:r for r in v["managed_polling"]}
    need({name:r["api"]for name,r in routes.items()}==choices,"unexpected routes")
    need(routes["SPI1"]["selects"]==[[0,1,0],[1,1,1]],"CS order or pad")
    sym=subprocess.check_output(["arm-none-eabi-nm",out/"firmware.elf"]).decode()
    for name in ("spi_transfer","spi_transfer_word","i2c_read","i2c_write"):
        need("__wrap_ss_driver_"+name in sym,"missing "+name)
    need(("HAL_I2C_Mem_Read" in sym and "HAL_I2C_Mem_Write" in sym)==(not tag.startswith("C")),
         "C0 HAL uses macros, other HAL uses Mem_Read and Mem_Write")
    need(("HAL_SPI_TransmitReceive" in sym)==(tag!="H743"),"SPI v3 must use manual close")
    if tag=="H743":
        need([routes[k]["guard_cycles"]for k in ("SPI1","SPI2")]==[64,128],"ES0392 guard")
        rates=command("editor",path)["rates"]
        need(rates["cpu_hz"]==64000000 and all(rates["peripheral_hz"][n]==32000000 for n in ("SPI1","SPI2")),
             "H7 HSI64 default kernel frequency")
        bridge=(out/"ss_vendor_bridge.c").read_text("utf8")
        control=bridge[bridge.index("static SsResult Bridge_HalExchange"):bridge.index("#ifdef SS_ROUTE_HAL_I2C")]
        (out/"generated_spi.inc").write_text(control,"utf8")
        exe=out/"spi_host.exe"
        root=Path(__file__).resolve().parents[2]
        subprocess.run(["gcc","-std=c11","-Werror","-Wall","-Wshadow","-I",root/"sdk/c/include","-I",out,
                        root/"tests/engineering/vendor_spi_host.c","-o",exe],check=True,timeout=20)
        subprocess.run([exe],check=True,timeout=3)
        report["host_guard_and_latches"]="PASS"
    if order:
        manifest=json.loads((path/plan["snapshot"]["prefix"]/"manifest.json").read_bytes())
        define=manifest["define"]
        deps=json.loads((out/"evidence.json").read_bytes())["dependencies"]["client"]
        need(define[:9]==order[:9] and any(k.lower().endswith("/"+define.lower()+".h") for k in deps),
             "wrong device selected in compiled dependencies")
        report.update(define=define,series=tag)
    report.update(managed=choices,selected_spi_pads=routes["SPI1"]["selects"],language=language,
                  guard_cycles={k:r["guard_cycles"]for k,r in routes.items()if "guard_cycles"in r},
                  snapshot=plan["snapshot"]["sha256"],rejected=rejected)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local",type=Path,required=True)
    p.add_argument("--out",type=Path)
    p.add_argument("--part",choices=PARTS)
    p.add_argument("--jobs",type=int,default=2)
    args=p.parse_args()
    parts=json.loads(args.local.read_bytes())["parts"]
    suite([k+("_rs" if k in ("G071","H743","F103") else "_c") for k in PARTS
           if args.part is None or k==args.part],lambda path,key:one(path,key,parts),args.out,args.jobs)
