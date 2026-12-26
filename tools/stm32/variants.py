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
import alternates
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
        if base:=spec.get("extends"):
            parent=data.get(base,{})
            require(parent.get("adapter")==base and not parent.get("extends") and
                    all(spec.get(k) for k in ("packages","densities","datasheet")) and
                    not set(spec)&{"adapter","reference","fixed"},"unknown or indirect prototype")
            require(all(parent["packages"].get(k)==p or
                        (k in spec.get("mask",{}) and k not in parent["packages"]) for k,p in spec["packages"].items()),
                    "package is not in the reused pin map")
            common={k:parent[k] for k in ("adapter","reference","gpio","mask","omit","tied") if k in parent}
            spec={**common,**spec,"mask":{**parent.get("mask",{}),**spec.get("mask",{})}}
        require(re.fullmatch("[cfgh][0-9][0-9a-z]{2}",family) and
                pads.PARTS.get(spec["adapter"])==spec["reference"],"unknown adapter group")
        require(re.fullmatch(r"https://www\.st\.com/resource/en/datasheet/[a-z0-9]+\.pdf",spec["datasheet"]),
                "expected datasheet URL")
        category=spec.get("g4_category",3 if spec["adapter"]=="g474" else 0)
        require(category==({"g431":2,"g441":2,"g491":4,"g4a1":4}.get(family,3)
                          if spec["adapter"]=="g474" else 0),"unexpected G4 die")
        for code,package in spec["packages"].items():
            mask=spec.get("mask",{}).get(code,spec["gpio"])
            omit=spec.get("absent",[])+spec.get("omit",{}).get(code,[])
            timer=spec.get("compare","TIM5" if spec["adapter"] in ("f407","g474","h743")
                           and "TIM5" not in omit else None)
            if timer:
                require(timer not in omit and (timer=="TIM5" or
                        timer=="TIM2" and ((category in (2,3,4) and "TIM5" in omit) or family in ("c071","g071"))),
                        "unreviewed budget source")
            package_code=code[1:] or "T"
            require(7<=len(mask)<={"h743":11,"f407":9}.get(spec["adapter"],7) and
                    all(0<=v<=65535 for v in mask) and not mask[0]&0x6000
                    and not (len(mask)>7 and mask[7]&3),"bad GPIO mask")
            require(re.fullmatch("(LQFP|UFQFPN|TSSOP)[0-9]+(_GP)?",package) and package_code in ("T","U","P") and
                    all(re.fullmatch("[A-Z0-9]+",i) for i in omit),"bad package")
            for density in spec["densities"]:
                part="STM32"+family.upper()+code[0]+density+package_code+"6"
                require(re.fullmatch("STM32[A-Z0-9]{6}[TUP]6",part) and part not in seen,"bad part code")
                seen.add(part)
                ram=spec.get("ram_kib",{}).get(density)
                banks=spec.get("banks_kib",{})
                alias=spec.get("ccm_alias")
                require(alias==(0x20005800 if category==2 else None),"invalid CCM alias policy")
                if category in (2,4):
                    require(banks and "TIM5" in omit,"missing G4 memory or budget exclusions")
                if banks:
                    layouts={"h742":(dict(Main=384,SRAM1=32,SRAM2=16,SRAM3=0),150,692),
                             2:(dict(Main=22,CCM=10),102,32),4:(dict(Main=96,CCM=16),102,112)}
                    require(layouts.get(category or family)==(banks,spec.get("irq_count"),spec.get("total_kib"))
                            and (category or spec["adapter"]=="h743") and not ram and "clock" not in spec,
                            "unreviewed memory variant")
                    ram=banks["Main"]+(banks["CCM"] if alias else 0)
                if "clock" in spec:
                    require(spec["clock"]==family and ram and ram>0 and 1<=spec["irq_count"]<240,
                            "incomplete clock/CPU variant")
                tied=spec.get("tied",{}).get(code,[])
                require(all(len(set(group))==len(group)>=2 and
                    all(re.fullmatch("P[A-K](?:[0-9]|1[0-5])",pad) and admitted(mask,pad)
                    for pad in group) for group in tied),"invalid shared pad group")
                default="stm32"+family+"xx.h"
                header=spec.get("headers",{}).get(density,spec.get("header",default))
                require(re.fullmatch("stm32"+family+r"x[x0-9a-z]\.h",header),"invalid CMSIS header")
                suffix=header[10]
                symbol=part[:9]+"x"+(suffix if suffix=="x" else suffix.upper())
                yield dict(mcu=part,series=header[:7]+"xx",symbol=symbol,reference=spec["reference"],family=family,driver=spec["adapter"],
                           fixed=code+density in spec.get("fixed",[]),tied=tied,package=package,
                           flash_bytes=sizes[density]*1024,gpio=mask,omit=omit,
                           extra=spec.get("extra",[]),clock=spec.get("clock"),ram=ram,irq_count=spec.get("irq_count"),
                           frequency=spec.get("frequency"),ip=spec.get("ip",{}),
                           banks=banks,ccm_alias=alias,timer=timer,g4_category=category,total=spec.get("total_kib"),header=header)


def admitted(mask,pad):
    bank=ord(pad[1])-65
    return 0<=bank<len(mask) and mask[bank]&(1<<int(pad[2:]))


def memory_for(row,domains):
    """Override reviewed region capacities while preserving the physical holes."""
    sizes=row["banks"]
    require(set(sizes)<={b["name"] for b in domains},"missing memory domain")
    banks=[]
    for b in domains:
        n=sizes[b["name"]]*1024 if b["name"] in sizes else b["size"]
        require(0<=n<=b["size"],"region exceeds prototype")
        if n:
            banks.append(dict(b,size=n))
    return banks


def link_domains(row,domains):
    """Use only one physical view of G43x/G44x CCM, RM0440 section 2."""
    banks=memory_for(row,domains)
    if row["ccm_alias"] is None:
        return banks
    main,ccm=banks
    alias=row["ccm_alias"]
    require(main["name"]=="Main" and main["link"] and main["dma12"] and
            ccm["name"]=="CCM" and not ccm["link"] and not ccm["dma12"] and
            ccm["address"]==0x10000000 and alias==main["address"]+main["size"] and
            alias+ccm["size"]==0x20008000,"non-contiguous CCM or duplicate link range")
    return [dict(main, size=main["size"]+ccm["size"],ccm_alias=alias,
                 ccm_bytes=ccm["size"],ccm_direct_excluded=ccm["address"])]


def check_gpio(row,desc,hd):
    """Check every admitted EXTI source and the GPIO bank arithmetic used by the port."""
    driver=row["driver"]
    name=row["mcu"]
    compact=driver in ("c031","c071","g071")
    f1=driver=="f103"
    rcc=desc["bases"]["RCC"]
    en,rst={"f103":(0x18,0x0c),"f407":(0x30,0x10),"g474":(0x4c,0x2c),
            "h743":(0xe0,0x88)}.get(driver,(0x34,0x24))
    reg=hd.macros.number
    for bank,mask in enumerate(row["gpio"]):
        if not mask:
            continue
        letter=chr(65+bank)
        pin="P"+letter
        key=("IOP" if f1 else "GPIO")+letter
        require(reg("GPIO"+letter+"_BASE")==desc["bases"]["GPIOA"]+1024*bank,
                f"{name} {pin} address disagreement")
        for operation,offset in (("enable",en),("reset",rst)):
            routes=hd.rcc.get(key,{}).get(operation,[])
            require(any(r["bit"]==bank+(2 if f1 else 0) and r["address"]==rcc+offset for r in routes),
                    f"{name} {pin} RCC {operation} disagreement")
        for line in range(16):
            if not mask>>line&1:
                continue
            ext=f"_EXTICR{line//4+1}_EXTI{line}_"
            if compact:
                # C0/G0 headers describe the field, not a constant for each port.
                matches=bank<=7 and reg("EXTI"+ext+"Msk")==7<<(8*(line%4))
            else:
                matches=reg(("AFIO" if f1 else "SYSCFG")+ext+pin)==bank<<(4*(line%4))
            require(matches,f"{name} {pin}{line} EXTI selection disagreement")
    return sum(m.bit_count() for m in row["gpio"])


def check_local(rows,lab):
    source=json.loads(checked_file(lab))
    db=Path(source["mx"])
    products=inventory.products(db)
    models=silicon.load()
    signals=list(pads.records(models,None))
    additional=list(alternates.records(signals))
    dma=tomllib.loads(checked_file(silicon.ROOT/"platform/stm32/streams.toml").decode())
    headers={}
    descriptions={}
    selectors={}
    aliases={}
    cache={}
    packages={}
    def load(name):
        item=inventory.lookup(products,name)
        if item["group"] not in cache:
            cache[item["group"]]=cube.details(db,name)
        return item,cache[item["group"]]
    # Check the union of physically present instances, not only those on
    # the first (often the smallest) package encountered for each header.
    common_omit={}
    for row in rows:
        key=row["header"]
        common_omit[key]=common_omit.get(key,set(row["omit"]))&set(row["omit"])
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
            selector=header.with_name(row["series"]+".h")
            text=checked_file(selector).decode("utf8","replace")
            include=r'#\s*(?:if|elif)\s+defined\s*\(\s*'+row["symbol"]+r'\s*\)\s*#\s*include\s+"'+re.escape(header.name)+'"'
            require(re.search(include,text),"CMSIS part selector disagreement "+name)
            desc=models[driver]
            selection={**desc, "instances": {k:v for k,v in desc["instances"].items() if k not in common_omit[header.name]}}
            selection["bases"]={k:v for k,v in desc["bases"].items() if k not in common_omit[header.name]}
            selection["instances"].update(extended)
            hd=descriptions[header.name]=silicon.Header(header)
            checks=silicon.compare(driver,selection,hd)
            # Pin-format controls are shared only by UART v2. I2C FLTR
            # is absent even on some F4s with otherwise identical I2C v1.
            reg=hd.macros.number
            modern=driver not in ("f103","f407")
            for bit,field in enumerate(("SWAP","RXINV","TXINV","DATAINV","MSBFIRST"),15):
                require(reg("USART_CR2_"+field)==(1<<bit if modern else None),name+" UART signal "+field)
            require(reg("USART_CR3_ONEBIT")== (None if driver=="f103" else 1<<11),name+" UART sampling")
            require(reg("USART_CR3_HDSEL")==8,name+" UART half-duplex")
            for index in range(4):
                channel=index+1
                offset=(index%2)*8
                prefix=f"TIM_CCMR{index//2+1}_IC{channel}"
                require(reg(prefix+"PSC")==12<<offset and reg(prefix+"F")==240<<offset,
                        name+" timer capture filter and prescaler")
                if driver!="f103":
                    require(reg(f"TIM_CCER_CC{channel}NP")==8<<(4*index),name+" both-edge polarity")
            # Only active modes of the exact IP are emitted. A different
            # register or address layout requires a reviewed adapter.
            oar=hd.peripheral("I2C1")["registers"].get("OAR1")
            require(oar and oar["offset"]==8 and oar["access"]=="read-write",name+" I2C slave address")
            slave=(dict(I2C_OAR1_OA1EN=32768,I2C_ISR_DIR=1<<16,I2C_ISR_ADDCODE=127<<17,
                        I2C_ISR_ADDR=8,I2C_ICR_ADDRCF=8,I2C_ISR_NACKF=16,I2C_ISR_STOPF=32)
                   if modern else dict(I2C_SR1_ADDR=2,I2C_SR2_TRA=4,I2C_SR1_STOPF=16,I2C_SR1_AF=1024))
            require(all(reg(k)==v for k,v in slave.items()),name+" I2C slave protocol")
            v3=driver=="h743"
            require(reg("SPI_CR2_FRF")== (None if v3 or driver=="f103" else 16),name+" SPI TI protocol")
            require(reg("SPI_CR2_NSSP")== (8 if modern and not v3 else None),name+" SPI NSS pulse")
            for k,v in dict(SSOM=1<<30,SSIOP=1<<28,SP=7<<19,IOSWP=1<<15,MIDI=240,MSSI=15).items():
                require(reg("SPI_CFG2_"+k)==(v if v3 else None),name+" SPI framing "+k)
            control=hd.peripheral("I2C1")["registers"].get("FLTR")
            if modern:
                require(reg("I2C_CR1_DNF")==15<<8 and reg("I2C_CR1_ANFOFF")==1<<12,name+" I2C filter")
            else:
                require(reg("I2C_CCR_DUTY")==1<<14,name+" I2C duty cycle")
            if row["clock"] in ("f401","f411"):
                require(control and control["access"]=="read-write" and control["offset"]==36 and
                        reg("I2C_FLTR_DNF")==15 and reg("I2C_FLTR_ANOFF")==16,name+" FLTR mismatch")
            else:
                require(not control and not reg("I2C_FLTR_DNF"),name+" new FLTR requires review")
            if driver=="f103":
                pads.verify_f103(hd)
            if driver in ("c071","g071"):
                require(row["timer"]=="TIM2" and hd.irq.get("TIM2")==15
                        and reg("TIM2_BASE")==0x40000000 and reg("__MPU_PRESENT")==1
                        and reg("__NVIC_PRIO_BITS")==2 and
                        all(reg(k)==1 for k in ("RCC_APBENR1_TIM2EN", "RCC_APBRSTR1_TIM2RST",
                                               "DBG_APB_FZ1_DBG_TIM2_STOP")) and
                        re.search(rb"(?m)^#define\s+IS_TIM_32B_COUNTER_INSTANCE\(INSTANCE\)[^\n]*==\s*TIM2\b",
                                  checked_file(header)),name+" incorrect Armv6-M compare binding")
            timer=None if "TIM5" in row["omit"] else 50
            if row["irq_count"]:
                require(1+max(hd.irq.values())==row["irq_count"] and hd.irq.get("TIM5")==timer,
                        name+" unexpected vector range or budget timer")
                if driver=="f407":
                    require(hd.macros.number("PWR_CR_VOS_Msk")==3<<14 and
                            hd.macros.number("RCC_PLLI2SCFGR_PLLI2SM_Pos")==
                            (0 if row["clock"]=="f411" else None),name+" PLL/power layout mismatch")
            if driver in ("g474","h743"):
                require(max(hd.irq.values())+1==desc["vectors"] and hd.irq.get("TIM5")==timer,
                        name+" unexpected vector range or budget timer")
            if driver=="g474":
                require(hd.macros.number("TIM_CCER_CC4NE")==1<<14 and
                        hd.macros.number("TIM_CCER_CC4NP")==1<<15,name+" unsupported CCER complementary bits")
                cat=row["g4_category"]
                reg=hd.macros.number
                if row["timer"]=="TIM2":
                    require(hd.irq.get("TIM2")==28 and reg("TIM2_BASE")==0x40000000 and
                            all(reg(k)==1 for k in ("RCC_APB1ENR1_TIM2EN","RCC_APB1RSTR1_TIM2RST",
                                                   "DBGMCU_APB1FZR1_DBG_TIM2_STOP")) and
                            re.search(rb"(?m)^#define\s+IS_TIM_32B_COUNTER_INSTANCE\(INSTANCE\)[^\n]*==\s*TIM2\b",
                                      checked_file(header)),name+" incorrect TIM2 compare binding")
                memory=(reg("SRAM1_SIZE_MAX")+reg("SRAM2_SIZE"),reg("CCMSRAM_SIZE"))
                require(memory==tuple(b["size"] for b in memory_for(row,desc["domains"])) and
                        reg("FLASH_OPTR_DBANK")==((1<<22) if cat==3 else None) and
                        reg("FLASH_WRP1AR_WRP1A_STRT_Msk")==(63 if cat==2 else 127) and
                        all(sum(bool(reg(f"DMA{i}_Channel{j}_BASE")) for j in range(1,9))==
                            (6 if cat==2 else 8) for i in (1,2)),name+" SRAM, DMA or option layout mismatch")
            headers[header.name]=dict(sha256=digest(checked_file(header)),instances=checks,
                define=row["symbol"],selector_sha256=digest(checked_file(selector)))
        selectors[name]=check_gpio(row,models[driver],descriptions[header.name])
        require(item["package"]==row["package"] and int(item["Flash"])*1024==row["flash_bytes"]
                and int(item["Ram"])==int(row["total"] or row["ram"] or ref["Ram"]) and item["Core"]==ref["Core"]
                and (item["Frequency"]==ref["Frequency"] if not row["frequency"] else int(item["Frequency"])==row["frequency"]),"incompatible CPU/package/density "+name)
        if row["banks"]:
            banks=link_domains(row,models[driver]["domains"])
            require((4 if driver=="h743" else 0)+sum(b["size"] for b in banks)//1024==row["total"] and
                    sum(b["size"] for b in banks if b["link"])==row["ram"]*1024,
                    "incorrect memory totals")
        if driver in ("c031","c071","g071"):
            require(int(item["Ram"])*1024==models[driver]["domains"][0]["size"],
                    "compact SRAM differs from linked region")
            file=inventory.xml(db/(item["group"]+".xml"))
            positions={}
            for node in file.findall(".//{*}Pin"):
                pin=node.attrib.get("Name","")
                if re.fullmatch("P[A-K][0-9]+",pin) and admitted(row["gpio"],pin):
                    positions.setdefault(node.attrib["Position"],set()).add(pin)
            tied={tuple(sorted(group)) for group in positions.values() if len(group)>1}
            require(tied=={tuple(sorted(group)) for group in row["tied"]},name+" physical pad mismatch")
        for b,pins in enumerate(row["gpio"]):
            for index in range(16):
                key=f"P{chr(65+b)}{index}"
                require(not (pins>>index&1) or key in info["pads"],name+" unavailable "+key)
        types=set(models[driver]["instances"])|{"GPIO","RCC","DMA","RTC","IWDG","WWDG","SDIO","SDMMC1","SDMMC2","QUADSPI"}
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
            types.update(("USB","QUADSPI1"))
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
        for group,device,options in additional:
            if group not in (driver,overlay) or device in row["omit"]:
                continue
            for pad,sig,af in options:
                if admitted(row["gpio"],pad):
                    signal=pads.reference_signal(driver,sig)
                    require(alternates.matches(driver,info["pads"][pad],signal,af),
                            f"{name} {pad} {sig} AF disagreement")
                    checked+=1
        if driver in ("h743","g474") and "QUADSPI" not in row["omit"]:
            target="stm32g474re" if driver=="g474" else "stm32h743zi"
            config=silicon.ROOT/"platform/database"/(target+".toml")
            quad=tomllib.loads(checked_file(config).decode())["QUADSPI"]
            require(quad["irq"]==models[driver]["quad"]["irq"],name+" QSPI IRQ mismatch")
            found=set()
            for pad,signal in quad["pins"].items():
                if not admitted(row["gpio"],pad):
                    continue
                alias=signal.replace("QUADSPI_","QUADSPI1_") if driver=="g474" else signal
                af=quad["af"] if "af" in quad else quad["pin_af"][pad]
                require(any(p["signal"]==alias and af in p["af"] for p in info["pads"][pad]),
                        f"{name} {pad} {alias} AF disagreement")
                found.add(signal.removeprefix("QUADSPI_"))
                checked+=1
            require(found=={"BK1_NCS","CLK",*(f"BK1_IO{i}" for i in range(4))}, name+" incomplete QSPI")
        if driver=="h743":
            config=silicon.ROOT/"platform/database/stm32h743zi.toml"
            devices=tomllib.loads(checked_file(config).decode())
            for card,path in models[driver]["sdmmc"].items():
                require(devices[card]["irq"]==path["irq"] and
                        info["ip"][card]["version"]=="sdmmc2_v1_0_Cube",
                        name+" "+card+" IRQ or IP mismatch")
                pins=devices[card]
                found=set()
                for pad,signal in pins["pins"].items():
                    if not admitted(row["gpio"],pad):
                        continue
                    af=pins["af"] if "af" in pins else pins["pin_af"][pad]
                    require(any(p["signal"]==signal and af in p["af"] for p in info["pads"][pad]),
                            f"{name} {pad} {signal} AF disagreement")
                    found.add(signal.removeprefix(card+"_"))
                    checked+=1
                require(found=={"CK","CMD","D0","D1","D2","D3"},name+" incomplete "+card)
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
    return dict(headers=headers,exti_sources=selectors,pin_routes=aliases,package_digests=packages,
                db=inventory.database_version(db),index_sha256=digest(checked_file(db/"families.xml")),
                license="Local semiconductor package and CubeMX checks only. No vendor inputs distributed.")


def render(rows):
    lines=["// @generated by tools/stm32/variants.py from SSRTOS rules.",
           "// variants.toml SHA256 "+digest(checked_file(CONFIG)),
           "use super::Variant;","#[rustfmt::skip]","pub const GROUPS: &[Variant] = &["]
    for row in rows:
        masks=",".join(f"0x{x:04x}" for x in row["gpio"])
        omit=json.dumps(row["omit"],separators=(",",":"))
        layout='Some(("%s",%d,%d))'%(row["clock"] or row["driver"],row["ram"]*1024,row["irq_count"]) if row["ram"] else 'None'
        groups=",".join("&"+json.dumps(group,separators=(",",":")) for group in row["tied"])
        lines.append('    Variant {g4_category:%d,budget_timer:%s,cmsis:("%s","%s"),tied:&[%s],layout:%s,mcu:"%s", reference:"%s", package:"%s", flash_bytes:%d, gpio:&[%s], omit:&%s, fixed:%s},'%(
                     row["g4_category"],{None:0,"TIM2":2,"TIM5":5}[row["timer"]],
                     row["series"],row["symbol"],groups,layout,row["mcu"],row["reference"],row["package"],row["flash_bytes"],masks,omit,str(row["fixed"]).lower()))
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
