"""Compile the reviewed SSRTOS silicon supplement. No vendor file is required to regenerate it."""
from pathlib import Path
import argparse
import json
import re
import tomllib

from cmsis import Header
from inventory import checked_output, IDENT, checked_file, digest, require

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "platform/stm32/silicon.toml"
RUST = ROOT / "platform/stm32/src/silicon.rs"
GROUPS = {"USART": "uart", "UART": "uart", "LPUART": "uart", "SPI": "spi", "I2C": "i2c", "TIM": "timer",
          "CAN": "can", "FDCAN": "can", "ADC":"adc", "DAC":"dac","LPTIM":"lptim"}


LAYOUT = CONFIG.with_name("layout.toml")


def registers():
    rows = tomllib.loads(checked_file(LAYOUT).decode("utf8"))
    for ip, values in rows.items():
        require(IDENT.fullmatch(ip) and len(set(values.values())) == len(values) and
                all(IDENT.fullmatch(k) and type(v) is int and 0<=v<4096 and v%4==0 for k,v in values.items()),
                "invalid word register layout " + ip)
    return rows


def load():
    models = tomllib.loads(checked_file(CONFIG).decode("utf8"))
    require(models.pop("schema") == 1, "wrong target descriptor schema")
    for name, item in models.items():
        parent=item.pop("extends",None)
        if parent:
            require(parent in list(models)[:list(models).index(name)] and
                    not (item["instances"].keys() & models[parent]["instances"].keys()),
                    "invalid, cyclic or overlapping IP extension")
            base=models[parent]
            # A different model sharing serial IP does not inherit the USB PHY.
            item.setdefault("usb_drd",None)
            item=models[name]={**base,**item,"instances":{**base["instances"],**item["instances"]}}
        require(IDENT.fullmatch(name) and item["startup"] == name, "bad platform key")
        used = set()
        overlay=item.get("extra",{})
        require(not item["instances"].keys() & overlay.keys(),"overlapping instance extension")
        for key, (base, bus, bit, irq) in {**item["instances"],**overlay}.items():
            require(IDENT.fullmatch(key) and 0x40000000 <= base < 0x60000000 and base % 4 == 0 and
                    base not in used and bus in item["bus"] and 0 <= bit < 32 and 0 <= irq < (240 if key in overlay else item["vectors"]),
                    "bad or duplicate instance " + key)
            used.add(base)
            route(item, key)
        for i, bank in enumerate(item["domains"]):
            lo, size = bank["address"], bank["size"]
            require(0 < size and 0 <= lo < lo + size <= 2**32 and not (bank["dma12"] and bank["tcm"])
                    and all(lo + size <= b["address"] or b["address"] + b["size"] <= lo
                            for b in item["domains"][:i]), "inconsistent memory regions")
        require(sum(d["link"] for d in item["domains"]) == 1, "one default link region required")
    return models


def route(model, key):
    if key in model.get("sdmmc",{}):
        s=model["sdmmc"][key]
        rcc=model["bases"]["RCC"]
        return dict(base=model["bases"][key],enable=rcc+s["gate"],reset=rcc+s["reset"],
                    bit=s["bit"],irq=s["irq"],clock=3,ip="sdmmc2",reset_bit=s["bit"],
                    reset_shared=False,selector=rcc+0x4c,shift=16)
    if key=="QUADSPI" and "quad" in model:
        q=model["quad"]
        rcc=model["bases"]["RCC"]
        return dict(base=model["bases"][key],enable=rcc+q["gate"],reset=rcc+q["reset"],
                    bit=q["bit"],irq=q["irq"],clock=3,ip="quadspi",reset_bit=q["bit"],
                    reset_shared=False,selector=rcc+q["mux"],shift=q["shift"],fifo=q["fifo"])
    base, bus, bit, irq = (model["instances"] if key in model["instances"] else model["extra"])[key]
    enable, reset, domain = model["bus"][bus]
    rcc = model["bases"]["RCC"]
    group = GROUPS[re.sub(r"\d+$", "", key)]
    ip = model["ip"][group]
    # The ADCRST group bit on F4 is not the per-converter enable bit.
    return dict(base=base, enable=rcc + enable, reset=rcc + reset, bit=bit, irq=irq, clock=domain, ip=ip,
                reset_bit=8 if ip=="adc_f4" else bit, reset_shared=ip in ("adc_f4","adc_g4") or
                ip=="adc_h7" and key!="ADC3" or key.startswith("FDCAN"))


def header_gates(name, key, header):
    """Include shared names before checking a route against the vendor header."""
    found=header.peripheral(key)
    if key=="QUADSPI" and name in {"g474","h743"}:
        found["rcc"]=header.rcc["QSPI"]
    if name=="g071" and key in ("USART3","USART4","LPUART1"):
        vector="USART3_4_LPUART1"
        found["irq"]={vector:header.irq[vector]}
    # ADCs share group IRQs and some reset lines. Never treat an
    # individual enable on F4 as permission to reset that ADC group.
    if key.startswith("DAC"):
        # G071 DAC1 shares IRQ 17 with TIM6 and LPTIM1. G474 DAC1/3 and
        # DAC2/4 share underrun IRQs with different timers. This data is
        # descriptive. Synchronous DAC never claims or acknowledges the combined IRQ.
        vector="TIM6_DAC_LPTIM1" if name=="g071" else "TIM7_DAC" if name=="g474" and key in ("DAC2","DAC4") else "TIM6_DAC"
        found["irq"]={vector:header.irq[vector]}
        if name=="h743":
            found["rcc"]=header.rcc["DAC12"]
    if key.startswith("ADC"):
        group={"c031":"ADC","c071":"ADC","g071":"ADC","f407":"ADC","g474":"ADC12" if key in ("ADC1","ADC2") else "ADC345",
               "h743":"ADC12" if key!="ADC3" else key}.get(name,key)
        vector={"c031":"ADC1","c071":"ADC1","g071":"ADC1_COMP","f103":"ADC1_2","f407":"ADC","h743":"ADC" if key!="ADC3" else key,
                "g474":"ADC1_2" if key in ("ADC1","ADC2") else key}[name]
        found["irq"]={vector:header.irq[vector]}
        found["rcc"]=dict(header.rcc[group],enable=header.rcc[key if name=="f407" else group]["enable"])
    return found


def compare(name, model, header):
    fpu = header.facts["fpu"]
    # Older F1 headers declare CM3_REV but omit FPU_PRESENT. The M3 has no FP extension.
    if fpu is None and model["cpu"] == "cortex-m3" and header.macros.number("__CM3_REV") is not None:
        fpu = 0
    if model["cpu"]=="cortex-m0plus":
        for ip, fields in {
            "RTC":dict(TR=0,DR=4,ICSR=12,PRER=16,CR=24,WPR=36),
            "WWDG":dict(CR=0,CFR=4,SR=8),
            "IWDG":dict(KR=0,PR=4,RLR=8,SR=12,WINR=16),
            "RCC":dict(APBENR1=0x3c,**({"BDCR":0x5c,"CSR":0x60} if model["backup_dbp"]
                                      else {"CSR1":0x5c,"CSR2":0x60})),
        }.items():
            registers_ip=header.peripheral(ip)["registers"]
            require(all(registers_ip[f]["offset"]==offset for f,offset in fields.items()),
                    name+" "+ip+" layout mismatch")
        backup="RCC_BDCR" if model["backup_dbp"] else "RCC_CSR1"
        require(header.macros.number("PWR_CR1_DBP")== (256 if model["backup_dbp"] else None)
                and all(header.macros.number(key)==value for key,value in {
                "RTC_ICSR_RSF":32, "RTC_ICSR_INIT":128, "RTC_ICSR_INITF":64, "RTC_ICSR_SHPF":8,
                "RTC_CR_FMT":64,"RTC_CR_BYPSHAD":32, "RTC_PRER_PREDIV_A":0x7f0000,
                backup+"_RTCEN":0x8000,backup+"_RTCSEL_Msk":0x300,
                "RCC_APBENR1_RTCAPBEN":0x400,"RCC_APBENR1_WWDGEN":0x800,
                "WWDG_CFR_WDGTB_Msk":0x3800,"WWDG_CFR_EWI":0x200,"IWDG_WINR_WIN_Msk":0xfff,
                }.items()),name+" backup or watchdog fields disagree")
        require(header.macros.number("ADC1_COMMON_BASE")==model["instances"]["ADC1"][0]+0x308
                and all(header.macros.number(key)==value for key,value in {
                "RCC_CCIPR_ADCSEL_Pos":30, "ADC_CFGR1_CHSELRMOD":1<<21,"ADC_SMPR_SMPSEL_Msk":0x7ffff00,
                "ADC_CFGR1_EXTSEL_Pos":6, "ADC_CFGR1_EXTEN_Pos":10, "ADC_CR_ADVREGEN":1<<28,
                "ADC_ISR_EOCAL":1<<11,"ADC_ISR_CCRDY":1<<13,"ADC_CFGR2_CKMODE_Pos":30,
                "ADC_CFGR2_LFTRIG_Pos":29,"ADC_CCR_PRESC_Pos":18,"ADC_CCR_VREFEN_Pos":22,
                "ADC_CHSELR_SQ8_Msk":15<<28}.items()),name+" compact ADC register mismatch")
        channels=sum(bool(re.fullmatch(r"DMA1_Channel\d",i)) for i in header.alias)
        require(channels==model["dma_channels"] and not any(i.startswith("DMA2_Channel") for i in header.alias)
                and header.macros.number("RCC_AHBENR_DMA1EN")==1
                and header.peripheral("RCC")["registers"]["AHBENR"]["offset"]==0x38
                and header.macros.number("DMAMUX1_Channel0_BASE")==model["bases"]["DMAMUX1"]
                and header.macros.number("DMAMUX_CxCR_DMAREQ_ID_Msk")>=63,
                name+" DMA channel topology mismatch")
        require(header.macros.number("__CM0PLUS_REV") is not None and
                header.macros.number("__NVIC_PRIO_BITS")==2,"unsupported compact core")
        if fpu is None:
            fpu=0
        require(all(header.macros.number(key)==value for key,value in {
            "RCC_CFGR_SW_Msk":7,"RCC_CFGR_SWS_Msk":56,"RCC_CFGR_HPRE_Msk":0xf00,
            "RCC_CFGR_PPRE_Msk":0x7000,"RCC_CR_HSIDIV_Msk":0x3800,
            "SYSCFG_CFGR1_PA11_RMP_Msk":8,"SYSCFG_CFGR1_PA12_RMP_Msk":16}.items()),
            name+" compact clock or pin control mismatch")
    if usb:=model.get("usb_drd"):
        require(header.irq["USB_DRD_FS"]==usb["irq"] and
                all(header.macros.number(key)==value for key,value in {
                "USB_DRD_BASE":usb["base"], "USB_DRD_PMAADDR":usb["pma"],
                "USB_DRD_PMA_SIZE":usb["bytes"],"CRS_BASE":usb["crs"],
                "USB_CHEP_UTYPE_Msk":0x600,"USB_CHEP_RX_STRX":0x3000,"USB_CHEP_TX_STTX":0x30,
                "USB_CHEP_VTRX":0x8000,"USB_CHEP_VTTX":128, "USB_CHEP_SETUP":2048,
                "USB_CNTR_HOST":1<<31, "USB_CNTR_USBRST":1,"USB_CNTR_SUSPEN":8,
                "USB_ISTR_RESET":0x400,"USB_DADDR_EF":128,"USB_BCDR_DPPU":1<<15,
                "RCC_CR_HSIUSB48ON":1<<22,"RCC_CR_HSIUSB48RDY":1<<23,
                "RCC_CCIPR2_USBSEL":1<<12,"RCC_APBENR1_USBEN":1<<13,
                "RCC_APBENR1_CRSEN":1<<16,"CRS_CR_AUTOTRIMEN":64,"CRS_CR_CEN":32,
                "CRS_CFGR_SYNCSRC_1":1<<29}.items()),name+" USB_DRD device field mismatch")
        registers_usb=header.peripheral("USB_DRD_FS")["registers"]
        require("BTABLE" not in registers_usb and
                all(registers_usb[k]["offset"]==v for k,v in dict(CHEP0R=0,CHEP1R=4,CHEP2R=8,
                    CNTR=64,ISTR=68,DADDR=76,BCDR=88).items()) and
                header.peripheral("RCC")["registers"]["CCIPR2"]["offset"]==88 and
                header.peripheral("CRS")["registers"]["CFGR"]["offset"]==4,
                name+" USB_DRD layout mismatch")
    require(header.facts["mpu"] == model["mpu"] and fpu == model["fpu"],
            name + " CPU feature mismatch")
    for key, base in model["bases"].items():
        actual=header.macros.number("SRAMCAN_BASE") if key=="SRAMCAN" else header.peripheral(key)["base"]
        require(actual == base, name + " fixed mapping conflict " + key)
    if "BDMA" in model["bases"]:
        regs = header.peripheral("BDMA_Channel0")["registers"]
        rcc = header.peripheral("RCC")["registers"]
        require(name=="h743" and all(regs[k]["offset"]==v for k,v in
                dict(CCR=0,CNDTR=4,CPAR=8,CM0AR=12,CM1AR=16).items())
                and all(header.macros.number("BDMA_Channel%d_BASE"%i)==model["bases"]["BDMA"]+8+20*i and
                        header.macros.number("DMAMUX2_Channel%d_BASE"%i)==model["bases"]["DMAMUX2"]+4*i
                        for i in range(8))
                and rcc["AHB4ENR"]["offset"]==0xe0 and rcc["AHB4LPENR"]["offset"]==0x108
                and all(header.macros.number(k)==v for k,v in dict(D3_SRAM_BASE=0x38000000,
                    RCC_AHB4ENR_BDMAEN=1<<21,RCC_AHB4LPENR_BDMALPEN=1<<21,
                    RCC_AHB4LPENR_SRAM4LPEN=1<<29,BDMA_CCR_DIR=16,BDMA_CCR_CIRC=32,
                    BDMA_CCR_MINC=128,BDMA_CCR_PSIZE=3<<8,BDMA_CCR_MSIZE=3<<10).items()),
                name+" BDMA register layout mismatch")
    if "QUADSPI" in model["bases"]:
        q=model["quad"]
        rcc=header.peripheral("RCC")["registers"]
        regs=header.peripheral("QUADSPI")["registers"]
        sel="CCIPR2" if name=="g474" else "D1CCIPR"
        require(q["fifo"]=={"g474":16,"h743":32}[name] and
                header.irq["QUADSPI"]==q["irq"]<model["vectors"] and
                all(regs[k]["offset"]==v for k,v in dict(CR=0,DCR=4,SR=8,FCR=12,DLR=16,CCR=20,
                                                         AR=24,DR=32).items()) and
                rcc["AHB3RSTR"]["offset"]==q["reset"] and
                header.macros.number("RCC_AHB3RSTR_QSPIRST_Pos")==q["bit"] and
                rcc["AHB3ENR"]["offset"]==q["gate"] and rcc[sel]["offset"]==q["mux"] and
                header.macros.number("RCC_AHB3ENR_QSPIEN_Pos")==q["bit"] and
                header.macros.number("RCC_"+sel+"_QSPISEL_Pos")==q["shift"] and
                all(header.macros.number(k)==v for k,v in dict(
                    QUADSPI_SR_FLEVEL_Msk=(2*q["fifo"]-1)<<8,QUADSPI_CR_PRESCALER_Msk=255<<24,
                    QUADSPI_SR_BUSY=32,QUADSPI_SR_TCF=2,QUADSPI_CR_ABORT=2).items()),
                name+" QUADSPI register or FIFO mismatch")
    for key,host in model.get("sdmmc",{}).items():
        path=route(model,key)
        dev=header.peripheral(key)
        rcc=header.peripheral("RCC")["registers"]
        require(name=="h743" and key in {"SDMMC1","SDMMC2"} and
                header.irq[key]==host["irq"]<model["vectors"] and
                all(any(e["address"]==path[k] and e["bit"]==path["bit"] for e in header.rcc[key][k])
                    for k in ("enable","reset")) and
                rcc["D1CCIPR"]["offset"]==0x4c and header.macros.number("RCC_D1CCIPR_SDMMCSEL_Pos")==16 and
                all(dev["registers"][k]["offset"]==v for k,v in dict(
                    POWER=0,CLKCR=4,ARG=8,CMD=12,RESPCMD=16,RESP1=20,RESP2=24,RESP3=28,DTIMER=36,
                    DLEN=40,DCTRL=44,DCOUNT=48,STA=52,ICR=56,IDMACTRL=80,IDMABASE0=88,FIFO=128).items()) and
                all(header.macros.number("SDMMC_"+k)==v for k,v in dict(
                    CLKCR_CLKDIV_Msk=1023,CLKCR_WIDBUS_Pos=14,IDMA_IDMAEN=1,CMD_CMDTRANS=64,
                    STA_DPSMACT=1<<12,STA_IDMATE=1<<27,STA_BUSYD0=1<<20).items()),
                name+" "+key+" register or RCC mismatch")
    if "DMA2D" in model["bases"]:
        dma2d=header.peripheral("DMA2D")["registers"]
        rcc=header.peripheral("RCC")["registers"]
        require(name=="h743" and header.irq["DMA2D"]==90 and
                all(dma2d[k]["offset"]==v for k,v in dict(CR=0,ISR=4,IFCR=8,FGMAR=12,
                    FGOR=16,FGPFCCR=28,OPFCCR=52,OCOLR=56,OMAR=60,OOR=64,NLR=68).items()) and
                all(rcc[k]["offset"]==v for k,v in dict(AHB3RSTR=0x7c,AHB3ENR=0xd4,AHB3LPENR=0xfc).items()) and
                all(header.macros.number(k)==v for k,v in dict(RCC_AHB3ENR_DMA2DEN=16,
                    RCC_AHB3LPENR_DMA2DLPEN=16,RCC_AHB3RSTR_DMA2DRST=16,
                    DMA2D_CR_START=1,DMA2D_CR_ABORT=4,DMA2D_ISR_TCIF=2,
                    DMA2D_ISR_TEIF=1,DMA2D_ISR_CEIF=32,DMA2D_ISR_CAEIF=8).items()),
                name+" DMA2D register layout mismatch")
    layouts = registers()
    for key in model["instances"]:
        expected = route(model, key)
        found = header_gates(name,key,header)
        for reg, offset in layouts.get(expected["ip"],{}).items():
            actual = found["registers"].get(reg,{}).get("offset")
            require(actual==offset, f"{name} {key}.{reg} expected {offset} found {actual}")
        if key.startswith("I2C") and model["cpu"]!="cortex-m0plus":
            require(header.irq[key+"_EV"]==expected["irq"] and header.irq[key+"_ER"]==expected["irq"]+1,
                    "I2C event/error vector pair mismatch: " + key)

        if key.startswith("LPTIM"):
            reg={"g071":"APBSMENR1","g474":"APB1SMENR1","h743":"APB1LLPENR" if key=="LPTIM1" else "APB4LPENR"}[name]
            field="SMEN" if name in ("g071","g474") else "LPEN"
            delta={"g071":16,"g474":32,"h743":40}[name]
            offset=header.peripheral("RCC")["registers"][reg]["offset"]
            require(offset == expected["enable"]-model["bases"]["RCC"]+delta and
                    header.macros.number(f"RCC_{reg}_{key}{field}_Pos")==expected["bit"],"LPTIM sleep gate mismatch")

        require(expected["base"] == found["base"] and expected["irq"] in found["irq"].values(),
                name + " address or IRQ mismatch " + key)
        for action in ("reset", "enable"):
            require(any(i["address"] == expected[action] and i["bit"] == expected["reset_bit" if action=="reset" else "bit"]
                        for i in found["rcc"].get(action, [])), name + " RCC " + action + " mismatch " + key)
    return len(model["instances"])


def render(models):
    lines = ["// @generated by tools/stm32/silicon.py from reviewed SSRTOS data. Edit silicon.toml.",
             "// Source SHA256 " + digest(checked_file(CONFIG)),
             "#[derive(Clone, Copy, Debug, Eq, PartialEq)]",
             "#[repr(C)]",
             "pub struct Instance {", "    pub base: u32,", "    pub enable: u32,", "    pub reset: u32,",
             "    pub bit: u8,", "    pub irq: u8,", "    pub clock: u8,", "    pub ip: Ip,", "}",
             "#[derive(Clone, Copy, Debug, Eq, PartialEq)]", "#[repr(u8)]", "pub enum Ip {"]
    ips = sorted({ip for model in models.values() for ip in model["ip"].values()},key=lambda i:(4 if i=="adc_cg" else 3 if i=="lptim" else 2 if i.startswith("dac") else int(i.startswith("adc")),i))
    for ip in ips:
        require(IDENT.fullmatch(ip), "unsupported IP name")
        lines.append("    " + ip.title().replace("_", "") + ",")
    lines += ["}", "", "// Register layout SHA256 " + digest(checked_file(LAYOUT)), "#[rustfmt::skip]", "pub mod layout {"]
    for ip, offsets in registers().items():
        lines.append(f"    pub mod {ip} {{")
        for reg, offset in offsets.items():
            lines.append(f"        pub const {reg}: u32 = {offset:#04x};")
        lines.append("    }")
    lines+=["}", ""]
    for name, model in models.items():
        lines += ["#[rustfmt::skip]", "pub mod " + name + " {", "    use super::{Instance, Ip};"]
        lines.append(f'    pub const HSI: u32 = {model["hsi"]};')
        for instance,host in model.get("sdmmc",{}).items():
            require(IDENT.fullmatch(instance),"bad card instance")
            path=route(model,instance)
            for k in ("enable","reset","bit"):
                lines.append(f'    pub const {instance}_{k.upper()}: u32 = {path[k]:#04x};')
        for k,v in model.get("quad",{}).items():
            lines.append(f'    pub const QUAD_{k.upper()}: u32 = {v:#04x};')
        if usb:=model.get("usb_drd"):
            for k,v in usb.items():
                lines.append(f'    pub const USB_{k.upper()}: u32 = {v:#010x};')
        if "backup_dbp" in model:
            lines.append(f'    pub const BACKUP_DBP: bool = {str(model["backup_dbp"]).lower()};')
        if "vref_channel" in model:
            lines.append(f'    pub const VREF_CHANNEL: u32 = {model["vref_channel"]};')
        if "dma_channels" in model:
            lines.append(f'    pub const DMA_CHANNELS: u8 = {model["dma_channels"]};')
        for key, base in sorted(model["bases"].items()):
            require(IDENT.fullmatch(key), "bad base identifier")
            lines.append(f"    pub const {key}: u32 = {base:#010x};")
        for key in [*model["instances"],*model.get("extra",{})]:
            r = route(model, key)
            ip = r["ip"].title().replace("_", "")
            lines.append(f'    pub const {key}: Instance = Instance {{ base: {r["base"]:#010x}, '
                         f'enable: {r["enable"]:#010x}, reset: {r["reset"]:#010x}, bit: {r["bit"]}, '
                         f'irq: {r["irq"]}, clock: {r["clock"]}, ip: Ip::{ip} }};')
        lines += ["}", ""]
    return "\n".join(lines).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="refresh only the designated generated Rust module")
    parser.add_argument("--local", type=Path)
    args = parser.parse_args()
    models = load()
    expected = render(models)
    if args.local:
        sources = json.loads(checked_file(args.local))["parts"]
        count = sum(compare(k, v, Header(Path(sources[k.upper()]["header"]))) for k, v in models.items())
        print("PASS checked against local CMSIS", count, "instance routes")
    checked_output(RUST,expected,args.write)
    print("PASS deterministic Rust silicon descriptors", len(models))


if __name__ == "__main__":
    main()
