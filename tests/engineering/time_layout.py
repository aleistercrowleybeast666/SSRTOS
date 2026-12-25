"""Cross-check actual Rust watchdog/RTC constants with installed ST device headers."""
import argparse
import json
from pathlib import Path
import re
import subprocess

from clock_fields import ROOT, CHIPS, sha

RTC=ROOT/"platform/stm32/src/rtc.rs"
WDT=RTC.with_name("watchdog.rs")


def layout(source,profile):
    block=re.search(rf"const {profile}: Hardware = (.*?);",source,re.S)[1].strip()
    if block.isidentifier():
        return layout(source,block)
    inherit=re.search(r"\.\.(\w+)",block)
    result=layout(source,inherit[1]) if inherit else {}
    for key,val in re.findall(r"(\w+): (\w+),",block):
        if val in ("COUNTER","true","false"):
            result[key]=int(val=="true")
        else:
            result[key]=int(val,0)
    return result


def check(part,local):
    spec=Path(local["header"])
    name=part.upper()
    src=RTC.read_text("utf8")
    r=layout(src,name)
    w=layout(WDT.read_text("utf8"),name)
    fields={}
    for key,value,bits in re.findall(r"^const (\w+): u32 = (\d+)(?: << (\d+))?;",src,re.M):
        fields[key]=int(value)<<int(bits or 0)
    f1=part=="f103"
    adv=part in ("g474","h743")
    n="1" if part=="h743" else ""
    reg={"f103":"APB1ENR","f407":"APB1ENR","h743":"APB3ENR","g474":"APB1ENR1"}[part]
    checks={
        "RTC_BASE":r["base"],"PWR_BASE":r["pwr"],
        "PWR_CR1_DBP" if adv else "PWR_CR_DBP":fields["DBP"],
        "offsetof(PWR_TypeDef, "+("CR1" if adv else "CR")+")":0,
        f"WWDG{n}_BASE":w["window"],f"IWDG{n}_BASE":w["independent"],
        "WWDG_CFR_WDGTB_Pos":w["shift"],f"RCC_{reg}_WWDG{n}EN_Pos":w["bit"],
        f"RCC_BASE + offsetof(RCC_TypeDef, {reg})":w["gate"]
    }
    regs={"IWDG":dict(KR=0,PR=4,RLR=8,SR=12),"WWDG":dict(CR=0,CFR=4,SR=8)}
    if w["has_window_register"]:
        regs["IWDG"]["WINR"]=16
    if f1:
        regs["RTC"]=dict(CRH=r["control"],CRL=fields["CRL"],PRLH=8,PRLL=12,CNTH=24,CNTL=28)
        checks.update(RTC_CRL_RTOFF=fields["RTOFF"],RTC_CRL_CNF=fields["CNF"],RTC_CRL_RSF=fields["SYNC"])
        checks["RTC_CRL_OWF|RTC_CRL_ALRF|RTC_CRL_SECF"]=r["preserve"]
    else:
        isr="ICSR" if part=="g474" else "ISR"
        regs["RTC"]=dict(TR=0,DR=4,CR=r["control"],PRER=fields["PRER"],WPR=fields["WPR"])
        regs["RTC"][isr]=fields["ISR"]
        for key,macro in [("INIT","INIT"),("READY","INITF"),("RSF","RSF")]:
            checks[f"RTC_{isr}_{macro}"]=fields[key]
        checks["RTC_CR_FMT|RTC_CR_BYPSHAD"]=0x60
        if isr=="ISR":
            flags="WUTF ALRAF ALRBF TSF TSOVF TAMP1F TAMP2F"
            if part=="h743":
                flags+=" TAMP3F ITSF"
            checks["|".join("RTC_ISR_"+k for k in flags.split())]=r["preserve"]
    for dev,table in regs.items():
        for key,off in table.items():
            checks[f"offsetof({dev}_TypeDef, {key})"]=off
    lines=["#include <stddef.h>",f'#include "{spec.name}"']
    lines.extend(f'_Static_assert(({k})=={v}u,"{k}");' for k,v in checks.items())
    cmd=["arm-none-eabi-gcc","-mcpu="+{"f103":"cortex-m3","h743":"cortex-m7"}.get(part,"cortex-m4"),
         "-std=gnu11","-mthumb","-ffreestanding","-fsyntax-only","-I",local["core"],"-I",local["cmsis"],
         "-D"+CHIPS[part],"-x","c","-"]
    p=subprocess.run(cmd,input="\n".join(lines).encode(),capture_output=True,timeout=30)
    if p.returncode:
        raise ValueError(part+" "+p.stderr.decode("utf8","replace")[:930])
    print("PASS",part,len(checks),"constants and offsets")
    return dict(cmsis=sha(spec),checks=len(checks),status="PASS")


if __name__=="__main__":
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--local",type=Path,required=True)
    args.add_argument("--out",type=Path)
    params=args.parse_args()
    local=json.loads(params.local.read_bytes())["parts"]
    out={k:check(k,local[k.upper()]) for k in CHIPS}
    if params.out:
        with params.out.open("x",encoding="utf8",newline="\n") as f:
            json.dump(dict(schema=1,profiles=out,rtc=sha(RTC),watchdog=sha(WDT),scope="compiler checks only"),
                      f,sort_keys=True,indent=2)
            f.write("\n")
