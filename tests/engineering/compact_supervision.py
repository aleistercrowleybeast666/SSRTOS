"""Build-only supervision. Never boot any image from this suite on a device."""
import argparse
from pathlib import Path
import re

from arm_fixture import build, command, need, policy, suite
from clock_build import preview
import rtc_build

PROFILES={
    "c031": ("STM32C031C6T6",12,"LSI"),
    "c071": ("STM32C071RBT6",48,"LSE"),
    "g071": ("STM32G071KBT6",64,"LSE"),
}


def fixture(path,key):
    mcu,mhz,clock=PROFILES[key]
    command("new",path,"minimal","--mcu",mcu)
    head=(path/"hardware.toml").read_text("utf8").split("devices =")[0].split("[pins]")[0]
    opts=dict(kernels={"RTC":clock})
    if clock=="LSE":
        opts.update(lse_hz=32768)
    plan=preview(mcu,dict(source="PLL_HSI" if key=="g071" else "HSI",
                          cpu_hz=mhz*1_000_000,options=opts),"solve")
    steps=[s[:3] for s in plan["initialization"]["steps"]]
    need([0x4002103c,1024,1024] in steps and
         [0x4002105c,0x8300,0x8100 if clock=="LSE" else 0x8200] in steps,"calendar gate")
    need(any(a==0x40007000 and m==1536 for a,m,_ in steps)==(key=="g071"),"power sequence")
    hw=re.sub(r"(?m)^cpu_hz\s*=.*$","",head)+plan["toml"]+"""
[[devices]]
name="RTC"
settings={init=1,allow_set=1}

[[devices]]
name="IWDG"
settings={init=1,prescaler=32,reload=999}

[[devices]]
name="WWDG"
settings={init=1,prescaler=128,reload=127,window=99}
"""
    grants="""    {device="RTC",rights=["read","write"],exclusive=true},
    {device="IWDG",rights=["read"],exclusive=true},
    {device="WWDG",rights=["read"],exclusive=true}"""
    code="clock.c" if key=="c031" else "clock.rs"
    config=policy("calendar",code,grants,False).replace("stack_bytes = 16384","stack_bytes = 2048")
    if code.endswith(".c"):
        app=rtc_build.C.replace("        if (ss_driver_rtc_read_try", """        uint32_t state;
        if (ss_driver_watchdog_status(SS_DEVICE_IWDG, &state) != SS_OK) { return; }
        if (ss_driver_watchdog_status(SS_DEVICE_WWDG, &state) != SS_OK) { return; }
        if (ss_driver_rtc_read_try""")
    else:
        app=rtc_build.RS.replace("while HANDLE_RTC","while HANDLE_IWDG.watchdog_status().is_ok() && HANDLE_WWDG.watchdog_status().is_ok() && HANDLE_RTC")
    return {"hardware.toml":hw,"system.toml":config,code:app}


def one(path,key):
    files=fixture(path,key)
    for name,val in files.items():
        (path/name).write_text(val,"utf8")
    command("validate",path)
    bad=[("allow_set=1","allow_set=0","RTC supports read"),
         ("prescaler=128","prescaler=256","prescaler"),
         ("prescaler=32","prescaler=32,manual=1","exclusive write"),
         ("window=99","window=128","window")]
    h=files["hardware.toml"]
    for before,after,label in bad:
        (path/"hardware.toml").write_text(h.replace(before,after),"utf8")
        command("validate",path,reject=label)
    (path/"hardware.toml").write_text(h,"utf8")
    table=("DEVICES",[4,5,7,20,21,22,36,38,39],"device table mismatch") if key=="g071" else None
    record=build(path,files,table)
    watchers=command("platform",path)["watchdogs"]
    need(len(watchers)==2 and all(w["refresh"]=="platform_tick" for w in watchers)
         and watchers[0]["nominal_period_us"]==1_000_000 and watchers[1]["prescaler"]==128,"supervision")
    record.update(watchdogs=watchers,rtc=PROFILES[key][-1],cpu_mhz=PROFILES[key][1],rejected=len(bad))
    return record


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--previous",action="store_true",help="recheck the shared F1/F4/G4/H7 paths")
    args=parser.parse_args()
    if args.previous:
        import watchdog_build
        def previous(path,key):
            kind,board,mode=key.split("_")
            return (rtc_build if kind=="rtc" else watchdog_build).one(path,board+"_"+mode)
        suite(["rtc_g474_protected","rtc_f103_standard","rtc_h743_reader","watchdog_g474_protected",
               "watchdog_f407_standard"],previous,args.out,3)
    else:
        suite(list(PROFILES),one,args.out,3)
