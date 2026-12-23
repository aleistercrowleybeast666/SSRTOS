"""Build a compact host catalog from reviewed grouping rules.

--local also checks each exported identity against the installed part index,
IP revisions, bonded pads and CMSIS. It never redistributes those inputs.
"""
from pathlib import Path
import argparse
import json
import re
import tomllib
import cube
import inventory
import pads
import silicon
import streams
from inventory import require, checked_file, digest

CONFIG=silicon.ROOT/"platform/stm32/variants.toml"
OUT=silicon.ROOT/"tools/config/src/chip/variants.rs"


def entries():
    data=tomllib.loads(checked_file(CONFIG).decode())
    sizes=data.pop("flash_kib")
    seen=set()
    for family,spec in data.items():
        require(re.fullmatch("[cfgh][0-9]{3}",family) and
                pads.PARTS.get(spec["adapter"])==spec["reference"],"unknown adapter group")
        require(re.fullmatch(r"https://www\.st\.com/resource/en/datasheet/[a-z0-9]+\.pdf",spec["datasheet"]),
                "expected datasheet URL")
        for code,package in spec["packages"].items():
            mask=spec.get("mask",{}).get(code,spec["gpio"])
            omit=spec.get("absent",[])+spec.get("omit",{}).get(code,[])
            package_code=code[1:] or "T"
            require(len(mask)==7 and all(0<=v<=65535 for v in mask) and not (mask[0]&0x6000),"bad GPIO mask")
            require(re.fullmatch("(LQFP|UFQFPN|TSSOP)[0-9]+(_GP)?",package) and package_code in ("T","U","P") and
                    all(re.fullmatch("[A-Z0-9]+",i) for i in omit),"bad package")
            for density in spec["densities"]:
                part="STM32"+family.upper()+code[0]+density+package_code+"6"
                require(re.fullmatch("STM32[A-Z0-9]{6}[TUP]6",part) and part not in seen,"bad part code")
                seen.add(part)
                ram=spec.get("ram_kib",{}).get(density)
                if "clock" in spec:
                    require(spec["clock"]==family and ram and ram>0 and 1<=spec["irq_count"]<240,
                            "incomplete clock/CPU variant")
                tied=spec.get("tied",{}).get(code,[])
                require(all(len(set(group))==len(group)>=2 and
                    all(re.fullmatch("P[A-G](?:[0-9]|1[0-5])",pad) and admitted(mask,pad)
                    for pad in group) for group in tied),"invalid shared pad group")
                yield dict(mcu=part,reference=spec["reference"],family=family,driver=spec["adapter"],
                           fixed=code+density in spec.get("fixed",[]),tied=tied,package=package,
                           flash_bytes=sizes[density]*1024,gpio=mask,omit=omit,
                           extra=spec.get("extra",[]),clock=spec.get("clock"),ram=ram,irq_count=spec.get("irq_count"),
                           frequency=spec.get("frequency"),ip=spec.get("ip",{}),
                           header=spec.get("headers",{}).get(density,spec.get("header")))


def admitted(mask,pad):
    bank=ord(pad[1])-65
    return 0<=bank<len(mask) and mask[bank]&(1<<int(pad[2:]))


def check_local(rows,lab):
    source=json.loads(checked_file(lab))
    db=Path(source["mx"])
    products=inventory.products(db)
    models=silicon.load()
    signals=list(pads.records(models,None))
    dma=tomllib.loads(checked_file(silicon.ROOT/"platform/stm32/streams.toml").decode())
    headers={}
    aliases={}
    cache={}
    packages={}
    def load(name):
        item=inventory.lookup(products,name)
        if item["group"] not in cache:
            cache[item["group"]]=cube.details(db,name)
        return item,cache[item["group"]]
    for row in rows:
        name=row["mcu"]
        driver=row["driver"]
        item,info=load(name)
        ref,_=load(row["reference"])
        _,model=load(pads.CATALOG_PARTS[driver])
        overlay=row["family"] if row["extra"] else driver
        extended={key:models[driver]["extra"][key]for key in row["extra"]}
        if extended:
            _,extra_ref=load(pads.CATALOG_PARTS[overlay])
            for key,route in extended.items():
                require(route[3]<row["irq_count"],name+" extra IRQ outside vector table")
                require(key in extra_ref["ip"] and extra_ref["ip"][key]["version"]==
                        model["ip"][re.sub(r"\d+$","1",key)]["version"],name+" extra IP version mismatch")
                if key not in row["omit"]:
                    require(key in info["ip"] and info["ip"][key]["version"]==extra_ref["ip"][key]["version"],
                            name+" missing or incompatible extra IP "+key)
        header=Path(source["parts"][driver.upper()]["header"])
        if row["header"]:
            header=header.with_name(row["header"])
        if header.name not in headers:
            desc=models[driver]
            selection={**desc, "instances": {k:v for k,v in desc["instances"].items() if k not in row["omit"]}}
            selection["instances"].update(extended)
            hd=silicon.Header(header)
            checks=silicon.compare(driver,selection,hd)
            if row["irq_count"]:
                require(1+max(hd.irq.values())==row["irq_count"] and hd.irq["TIM5"]==50,
                        name+" unexpected vector range or budget timer")
                require(hd.macros.number("PWR_CR_VOS_Msk")==3<<14 and
                        hd.macros.number("RCC_PLLI2SCFGR_PLLI2SM_Pos")==
                        (0 if row["clock"]=="f411" else None),name+" PLL/power layout mismatch")
            headers[header.name]=dict(sha256=digest(checked_file(header)),instances=checks)
        require(item["package"]==row["package"] and int(item["Flash"])*1024==row["flash_bytes"]
                and int(item["Ram"])==int(row["ram"] or ref["Ram"]) and item["Core"]==ref["Core"]
                and (item["Frequency"]==ref["Frequency"] if not row["frequency"] else int(item["Frequency"])==row["frequency"]),"incompatible CPU/package/density "+name)
        if driver in ("c031","c071","g071"):
            require(int(item["Ram"])*1024==models[driver]["domains"][0]["size"],
                    "compact SRAM differs from linked region")
            file=inventory.xml(db/(item["group"]+".xml"))
            positions={}
            for node in file.findall(".//{*}Pin"):
                pin=node.attrib.get("Name","")
                if re.fullmatch("P[A-G][0-9]+",pin) and admitted(row["gpio"],pin):
                    positions.setdefault(node.attrib["Position"],set()).add(pin)
            tied={tuple(sorted(group)) for group in positions.values() if len(group)>1}
            require(tied=={tuple(sorted(group)) for group in row["tied"]},name+" physical pad mismatch")
        for b,pins in enumerate(row["gpio"]):
            for index in range(16):
                key=f"P{chr(65+b)}{index}"
                require(not (pins>>index&1) or key in info["pads"],name+" unavailable "+key)
        types=set(models[driver]["instances"])|{"GPIO","RCC","DMA","RTC","IWDG","WWDG","SDIO","SDMMC1","QUADSPI"}
        if driver=="f407":
            types.add("USB_OTG_FS")
            for signal,spec in {**dma[driver],**dma.get(overlay,{})}.items():
                instance=signal.split("_")[0]
                if instance in row["omit"]:
                    continue
                streams.verify(driver,info,signal,streams.choices(driver,spec))
        if driver=="h743":
            types|={"IWDG1","WWDG1","FMC"}
        if driver=="g474":
            types.add("USB")
        if driver=="f103":
            types.add("CAN")
        for dev in sorted(types):
            if dev in row["omit"]:
                continue
            if dev not in model["ip"]:
                continue
            require(dev in info["ip"] and info["ip"][dev]["version"]==row["ip"].get(dev,model["ip"][dev]["version"]),
                    name+" incompatible or absent IP "+dev)
        checked=0
        for group,device,options in signals:
            if group not in (driver,overlay) or device in row["omit"]:
                continue
            for pad,(sig,af) in options.items():
                if not admitted(row["gpio"],pad):
                    continue
                signal=pads.reference_signal(driver,sig)
                require(any(p["signal"]==signal and (driver=="f103" or device.startswith(("ADC","DAC")) or int(af) in p["af"])
                        for p in info["pads"][pad]),f"{name} {pad} {sig} AF disagreement")
                if driver in ("g474","h743") and signal.endswith("_RTS"):
                    require(any(p["signal"]==signal[:-3]+"DE" and int(af) in p["af"] for p in info["pads"][pad]),
                            f"{name} {pad} DE mismatch")
                checked+=1
        # Non-generic pin sets retained in the adapter. A larger package
        # must support every advertised FMC mapping, including both NWE pads.
        for family,block,filename in (("h743","FMC","stm32h743zi"),("g474","USB","stm32g474re")):
            if driver!=family or block in row["omit"]:
                continue
            path=silicon.ROOT/"platform/database"/(filename+".toml")
            target=tomllib.loads(checked_file(path).decode())[block]
            for pad,signal in target["pins"].items():
                require(admitted(row["gpio"],pad) and any(p["signal"]==signal
                        and ("af" not in target or target["af"] in p["af"]) for p in info["pads"].get(pad,[])),
                        f"{name} {pad} {signal} unavailable")
                checked+=1
        aliases[name]=checked
        file=db/(item["group"]+".xml")
        packages[file.name]=digest(checked_file(file))
    return dict(headers=headers,pin_routes=aliases,package_digests=packages,
                db=inventory.database_version(db),index_sha256=digest(checked_file(db/"families.xml")),
                license="Local semiconductor package and CubeMX checks only. No vendor inputs distributed.")


def render(rows):
    lines=["// @generated by tools/stm32/variants.py from SSRTOS rules.",
           "// variants.toml SHA256 "+digest(checked_file(CONFIG)),
           "use super::Variant;","#[rustfmt::skip]","pub const GROUPS: &[Variant] = &["]
    for row in rows:
        masks=",".join(f"0x{x:04x}" for x in row["gpio"])
        omit=json.dumps(row["omit"],separators=(",",":"))
        layout='Some(("%s",%d,%d))'%(row["clock"],row["ram"]*1024,row["irq_count"]) if row["clock"] else 'None'
        groups=",".join("&"+json.dumps(group,separators=(",",":")) for group in row["tied"])
        lines.append('    Variant {tied:&[%s],layout:%s,mcu:"%s", reference:"%s", package:"%s", flash_bytes:%d, gpio:[%s], omit:&%s, fixed:%s},'%(
                     groups,layout,row["mcu"],row["reference"],row["package"],row["flash_bytes"],masks,omit,str(row["fixed"]).lower()))
    return ("\n".join(lines+["];",""])).encode()


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--write",action="store_true")
    parser.add_argument("--local",type=Path)
    parser.add_argument("--record",type=Path)
    args=parser.parse_args()
    rows=list(entries())
    evidence=check_local(rows,args.local) if args.local else None
    OUT.parent.mkdir(exist_ok=True)
    inventory.checked_output(OUT,render(rows),args.write)
    if args.record:
        require(evidence,"--local required")
        evidence.update(rules_sha256=digest(checked_file(CONFIG)),result_sha256=digest(checked_file(OUT)),
                        scope="offline agreement checks without physical or timing evidence")
        with args.record.open("x",encoding="utf8",newline="\n") as f:
            json.dump(evidence,f,indent=2,sort_keys=True)
            f.write("\n")
    print("PASS",len(rows),"STM32 order codes,",sum(not d["fixed"] for d in rows),"extensions",
          "with local CMSIS and CubeMX" if evidence else "from SSRTOS descriptions")


if __name__=="__main__":
    main()
