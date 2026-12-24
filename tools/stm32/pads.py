"""Compile hand-reviewed package routes for the host. Installed vendor inputs are optional checks."""
import argparse
import json
from pathlib import Path
import re
import tomllib

import cube
import alternates
import silicon
from inventory import checked_output, checked_file, digest, require

ROOT = silicon.ROOT
CONFIG = ROOT/"platform/stm32/pads.toml"
RUST = ROOT/"tools/config/src/instances.rs"
PARTS = dict(c031="STM32C031C6T6", c071="STM32C071RBT6", g071="STM32G071RBT6", f103="STM32F103C8T6", f407="STM32F407VET6", g474="STM32G474RET6", h743="STM32H743ZIT6")
# Check the routing superset on a larger package where the primary
# development board does not expose every controller. variants.py checks
# each individual order code before filtering by its bonded GPIO masks.
CATALOG_PARTS = {**PARTS,"f103":"STM32F103VBT6","g474":"STM32G474QET6","f407":"STM32F407IGT6","h743":"STM32H743BIT6"}
# A profile may add a controller present on its silicon but absent from the
# reference die. Never give the reference part a union of the variants' pads.
RULES = tomllib.loads(checked_file(CONFIG.with_name("variants.toml")).decode("utf8"))
OVERLAYS = {key:row for key,row in RULES.items() if "extra" in row}
CATALOG_PARTS.update({key:row["catalog"] for key,row in OVERLAYS.items()})
def adapter(key):
    return OVERLAYS[key]["adapter"] if key in OVERLAYS else key


SIGNALS = dict(lptim=[],dac=["OUT1","OUT2"],can=["TX","RX"],uart=["TX","RX"],spi=["NSS","SCK","MISO","MOSI"],i2c=["SCL","SDA"],timer=["CH1","CH2","CH3","CH4"])


# AFIO_MAPR choices in the same order as the corresponding F103 rows.
# A missing channel (e.g. TIM3_CH1 on PB4) stays reserved for SWJ.
F1_GROUPS={
    "I2C1":(("I2C1_REMAP",0x02),),
    "USART1":(("USART1_REMAP",0x04),),
    "USART2":(("USART2_REMAP",0x08),),
    "USART3":(("USART3_REMAP_PARTIALREMAP",0x10),("USART3_REMAP_FULLREMAP",0x30)),
    "TIM1":(("TIM1_REMAP_PARTIALREMAP",0x40),("TIM1_REMAP_FULLREMAP",0xc0)),
    "TIM2":(("TIM2_REMAP_PARTIALREMAP2",0x200),),
    "TIM3":(("TIM3_REMAP_PARTIALREMAP",0x800),("TIM3_REMAP_FULLREMAP",0xc00)),
    "TIM4":(("TIM4_REMAP",0x1000),),
    "CAN1":(("CAN_REMAP_REMAP2",0x4000),),
}


def verify_f103(h):
    for choices in F1_GROUPS.values():
        for key,value in choices:
            require(h.macros.number("AFIO_MAPR_"+key)==value,"F103 MAPR "+key+" mismatch")
    require(h.macros.number("AFIO_MAPR_SWJ_CFG")==7<<24 and
            any(r["bit"]==0 and r["address"]==0x40021018 for r in h.rcc["AFIO"]["enable"]),
            "F103 MAPR debug or AFIO gate mismatch")


def f103_table():
    devices=tomllib.loads(checked_file(CONFIG).decode("utf8"))["f103"]
    lines=["pub type AfioGroups = &'static [(u32,&'static [&'static str])];",
           "#[rustfmt::skip]", "pub const AFIO: &[(&str, AfioGroups)] = &["]
    for name,choices in F1_GROUPS.items():
        variants=[]
        for bits,group in zip([0]+[n for _,n in choices],devices[name],strict=True):
            pads=",".join(f'"{pin}"' for pin in group.split() if pin!="-")
            variants.append(f'(0x{bits:04x},&[{pads}])')
        lines.append(f'    ("{name}",&[{",".join(variants)}]),')
    return lines+["];",""]


def reference_signal(driver,signal):
    if driver=="f103" and signal.startswith("CAN1_"):
        return "CAN_"+signal[5:]
    return signal.replace("_CS","_NSS")


def records(models, db):
    data = tomllib.loads(checked_file(CONFIG).decode("utf8"))
    for driver, devices in data.items():
        local = cube.details(db, CATALOG_PARTS[driver]) if db else None
        source=models[adapter(driver)]
        if driver in OVERLAYS:
            require(set(devices)==set(OVERLAYS[driver]["extra"]),"overlay routing mismatch "+driver)
        for name, choices in devices.items():
            require(name in source["extra" if driver in OVERLAYS else "instances"], "pad without instance " + name)
            group = silicon.GROUPS[re.sub(r"\d+$","",name)]
            signals = SIGNALS[group] if group!="adc" else ["IN"+("P" if driver=="h743" else "")+str(n) for n in range(23 if driver in ("c031","c071") else 20)]
            pins = {}
            for group_of_pads in choices:
                pads=group_of_pads.split()
                labels=signals+["CH1N","CH2N","CH3N"] if group=="timer" and len(pads)==7 else signals
                if group=="timer" and len(pads)==8:
                    require(driver=="g474" and name in ("TIM1","TIM8","TIM20"),"CH4N unavailable")
                    labels=signals+["CH1N","CH2N","CH3N","CH4N"]
                if group=="uart" and len(pads)==4:
                    labels=signals+["RTS","CTS"]
                for role,pad in zip(labels,pads,strict=True):
                    if pad=="-":
                        require(group in ('adc','timer','dac','uart'),'unrouted pad')
                        continue
                    require(re.fullmatch(r"P[A-K](?:[0-9]|1[0-5])(?:\.(?:[0-9]|1[0-5]))?",pad), "bad pin " + pad)
                    key,_,af = pad.partition(".")
                    signal=name+"_"+role
                    require((driver=="f103" or group in ("adc","dac"))== (not af),"missing or invalid AF")
                    if local:
                        choices_for_pad = local["pads"].get(key, [])
                        require(any(d["signal"]==reference_signal(driver,signal) and (not af or int(af) in d["af"])
                                    for d in choices_for_pad), f"{driver} {name} {pad} {role} AF conflict")
                        if role=="RTS" and driver in ("h743","g474"):
                            require(any(d["signal"]==name+"_DE" and int(af) in d["af"] for d in choices_for_pad),
                                    f"{driver} {name} missing DE alias on {pad}")
                    exposed = name+"_CS" if role=="NSS" else signal
                    require(pins.setdefault(key,(exposed,af or "0"))==(exposed,af or "0"),"conflicting pad")
            yield driver, name, pins


def render(rows,additional):
    lines = ["// @generated by tools/stm32/pads.py. Host catalog only. Edit pads.toml.",
             "// SSRTOS wiring SHA256 " + digest(checked_file(CONFIG)),
             "// Supplemental AF SHA256 " + digest(checked_file(alternates.CONFIG)),
             "use ss_stm32::silicon::{self, Instance};",
             "pub type Pad = (&'static str, &'static str, u8);",
             "#[rustfmt::skip]","pub const ROUTES: &[(&str,&str,Instance,&[Pad])] = &["]
    for driver, name, pins in rows:
        items = ",".join(f'("{pad}","{sig}",{af})' for pad,(sig,af) in sorted(pins.items()))
        lines.append(f'    ("{driver}","{name}",silicon::{adapter(driver)}::{name},&[{items}]),')
    lines+=["];","", "#[rustfmt::skip]","pub const ALTERNATES: &[(&str,&str,&[Pad])] = &["]
    for family,name,choices in additional:
        items=",".join(f'("{pin}","{signal}",{af})' for pin,signal,af in choices)
        lines.append(f'    ("{family}","{name}",&[{items}]),')
    lines+=["];",""]+f103_table()+["pub fn base_driver(profile: &str) -> &str {", "    match profile {"]
    for name,rule in OVERLAYS.items():
        require(rule["clock"]==name and re.fullmatch("[a-z][0-9]{3}",name) and adapter(name) in PARTS,
                "invalid variant adapter")
        lines.append(f'        "{name}" => "{adapter(name)}",')
    lines+=["        _ => profile,","    }","}",""]
    return "\n".join(lines).encode()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path)
    parser.add_argument("--write",action="store_true")
    args=parser.parse_args()
    db=Path(json.loads(checked_file(args.local))["mx"]) if args.local else None
    rows=list(records(silicon.load(),db))
    additional=list(alternates.records(rows))
    if db:
        catalog={}
        for group,name,choices in additional:
            if group not in catalog:
                catalog[group]=cube.details(db,CATALOG_PARTS[group])
            for pin,signal,af in choices:
                require(alternates.matches(adapter(group),catalog[group]["pads"].get(pin,[]),
                        reference_signal(group,signal),af),f"{group} {pin} {signal} AF disagreement")
    result=render(rows,additional)
    checked_output(RUST,result,args.write)
    print("PASS",len(rows),"instances,",sum(len(pins) for _,_,pins in rows),"primary signals,",
          sum(len(options) for _,_,options in additional),"alternatives",
          "checked against CubeMX" if db else "reproduced from SSRTOS input")


if __name__=="__main__":
    main()
