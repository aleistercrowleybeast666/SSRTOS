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
from inventory import require, checked_file, digest

CONFIG=silicon.ROOT/"platform/stm32/variants.toml"
OUT=silicon.ROOT/"tools/config/src/chip/variants.rs"


def entries():
    data=tomllib.loads(checked_file(CONFIG).decode())
    sizes=data.pop("flash_kib")
    seen=set()
    for family,spec in data.items():
        require(re.fullmatch("[fgh][0-9]{3}",family) and
                pads.PARTS.get(spec["adapter"])==spec["reference"],"unknown adapter group")
        require(re.fullmatch(r"https://www\.st\.com/resource/en/datasheet/[a-z0-9]+\.pdf",spec["datasheet"]),
                "expected datasheet URL")
        for code,package in spec["packages"].items():
            mask=spec.get("mask",{}).get(code,spec["gpio"])
            omit=spec.get("omit",{}).get(code,[])
            require(len(mask)==7 and all(0<=v<=65535 for v in mask) and not (mask[0]&0x6000),"bad GPIO mask")
            require(re.fullmatch("LQFP[0-9]+",package) and
                    all(re.fullmatch("[A-Z0-9]+",i) for i in omit),"bad package")
            for density in spec["densities"]:
                part="STM32"+family.upper()+code+density+"T6"
                require(re.fullmatch("STM32[A-Z0-9]{6}T6",part) and part not in seen,"bad part code")
                seen.add(part)
                yield dict(mcu=part,reference=spec["reference"],family=family,driver=spec["adapter"],
                           fixed=code+density in spec.get("fixed",[]),package=package,
                           flash_bytes=sizes[density]*1024,gpio=mask,omit=omit,header=spec.get("header"))


def admitted(mask,pad):
    bank=ord(pad[1])-65
    return 0<=bank<len(mask) and mask[bank]&(1<<int(pad[2:]))


def check_local(rows,lab):
    source=json.loads(checked_file(lab))
    db=Path(source["mx"])
    products=inventory.products(db)
    models=silicon.load()
    signals=list(pads.records(models,None))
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
        header=Path(source["parts"][driver.upper()]["header"])
        if row["header"]:
            header=header.with_name(row["header"])
        if row["family"] not in headers:
            checks=silicon.compare(driver,models[driver],silicon.Header(header))
            headers[row["family"]]=dict(name=header.name,sha256=digest(checked_file(header)),instances=checks)
        require(item["package"]==row["package"] and int(item["Flash"])*1024==row["flash_bytes"]
                and item["Ram"]==ref["Ram"] and item["Core"]==ref["Core"]
                and item["Frequency"]==ref["Frequency"],"incompatible CPU/package/density "+name)
        for b,pins in enumerate(row["gpio"]):
            for index in range(16):
                key=f"P{chr(65+b)}{index}"
                require(not (pins>>index&1) or key in info["pads"],name+" unavailable "+key)
        types=set(models[driver]["instances"])|{"GPIO","RCC","DMA","RTC","IWDG","WWDG","SDIO","SDMMC1","QUADSPI"}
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
            require(dev in info["ip"] and info["ip"][dev]["version"]==model["ip"][dev]["version"],
                    name+" incompatible or absent IP "+dev)
        checked=0
        for group,device,options in signals:
            if driver!=group or device in row["omit"]:
                continue
            for pad,(sig,af) in options.items():
                if not admitted(row["gpio"],pad):
                    continue
                signal=pads.reference_signal(driver,sig)
                require(any(p["signal"]==signal and (af=="0" or int(af) in p["af"])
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
        lines.append('    Variant {mcu:"%s", reference:"%s", package:"%s", flash_bytes:%d, gpio:[%s], omit:&%s, fixed:%s},'%(
                     row["mcu"],row["reference"],row["package"],row["flash_bytes"],masks,omit,str(row["fixed"]).lower()))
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
