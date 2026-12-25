"""Check every installed RCC selector against local CMSIS and active ST HAL defines."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tomllib

ROOT=Path(__file__).resolve().parents[2]
CHIPS={"f103":"STM32F103xB","f407":"STM32F407xx","g474":"STM32G474xx","h743":"STM32H743xx"}
REGS={"f103":{4:"CFGR"},"f407":{8:"CFGR"},
      "g474":{0x88:"CCIPR",0x9c:"CCIPR2"},
      "h743":{0x4c:"D1CCIPR",0x50:"D2CCIP1R",0x54:"D2CCIP2R",0x58:"D3CCIPR"}}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def symbol(part,key,source):
    if part=="f103":
        return "RCC_USBCLKSOURCE_"+("PLL_DIV1_5" if source=="PLL1_1P5" else "PLL")
    if part=="f407":
        return "RCC_I2SCLKSOURCE_PLLI2S"
    if key=="PER":
        return "RCC_CLKPSOURCE_"+source
    if key=="QUADSPI":
        key="QSPI"
    if part=="h743":
        source={"HCLK":"D1HCLK","PCLK1":"D2PCLK1","PCLK2":"D2PCLK2","PCLK4":"D3PCLK1","PER":"CLKP"}.get(source,source)
    if source.startswith("PLL"):
        source="PLL" if source[3]=="1" else source[:4]
    return f"RCC_{key}CLKSOURCE_{source}"


def check(part,data,local):
    inc=Path(local["hal"])
    spec=Path(local["header"])
    vendor=next(inc.glob("*hal_rcc_ex.h"))
    base=next(inc.glob("*hal_rcc.h"))
    lines=["#include <stddef.h>",f'#include "{spec.name}"',f'#include "{base.name}"',f'#include "{vendor.name}"']
    words=0
    used={}
    for key,desc in data.items():
        offset=desc["reg"]
        reg=REGS[part][offset]
        mask=((1<<desc["bits"])-1)<<desc["shift"]
        assert not used.get(reg,0)&mask and len(desc["sources"])<=1<<desc["bits"]
        used[reg]=used.get(reg,0)|mask
        field={"QUADSPI":"QSPI","PER":"CKPER","USART234578":"USART28"}.get(key,key)+"SEL"
        if part=="f103":
            field="USBPRE"
        elif part=="f407":
            field="I2SSRC"
        elif part=="g474" and key=="USB":
            field="CLK48SEL"
        lines.append(f'_Static_assert(offsetof(RCC_TypeDef,{reg})=={offset},"{reg}");')
        lines.append(f'_Static_assert(RCC_{reg}_{field}=={mask}u,"{key} mask");')
        for i,source in enumerate(desc["sources"]):
            if not source:
                continue
            name=symbol(part,key,source)
            lines.append(f'_Static_assert({name}=={i<<desc["shift"]}u,"{key} {source}");')
            words+=1
    cmd=["arm-none-eabi-gcc","-mcpu="+{"f103":"cortex-m3","h743":"cortex-m7"}.get(part,"cortex-m4"),
         "-std=gnu11","-mthumb","-ffreestanding","-fsyntax-only","-I",local["core"],"-I",local["cmsis"],
         "-I",str(inc),"-D"+CHIPS[part],"-x","c","-"]
    p=subprocess.run(cmd,input="\n".join(lines).encode(),capture_output=True,timeout=30)
    if p.returncode:
        raise ValueError(part+" "+p.stderr.decode("utf8","replace")[:1340])
    print("PASS",part,len(data),"fields",words,"source codes")
    return dict(cmsis=sha(spec),hal=sha(base),hal_ex=sha(vendor),fields=len(data),encodings=words,status="PASS")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--local",type=Path,required=True)
    args.add_argument("--out",type=Path)
    params=args.parse_args()
    local=json.loads(params.local.read_bytes())["parts"]
    path=ROOT/"platform/stm32/selectors.toml"
    targets=tomllib.loads(path.read_text("utf8"))
    out={k:check(k,v,local[k.upper()]) for k,v in targets.items()}
    if params.out:
        with params.out.open("x",encoding="utf8",newline="\n") as f:
            json.dump(dict(schema=1,profiles=out,selector_sha256=sha(path),scope="compiler checks only"),
                      f,sort_keys=True,indent=2)
            f.write("\n")
