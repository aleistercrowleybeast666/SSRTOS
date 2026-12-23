"""STM32F40x/411 share the register engine, never a union of packages or streams."""
import argparse
import json
from pathlib import Path

from arm_fixture import command, policy, build, need, suite
from multics_build import C, RS

CASES={
    "F401VCT6_irq_c":("SPI4","PE4 PE2 PE5 PE6",None,False),
    "F401VET6_dma_rs":("SPI4","PE11 PE12 PE13 PE14",(9,10),True),
    "F411CEU6_dma_c":("SPI4","PB12 PB13 PA11 PA1",(13,10),True),
    "F411RET6_irq_rs":("SPI5","PB1 PB0 PA12 PA10",None,True),
    "F411VET6_dma_c":("SPI5","PE4 PE2 PE5 PE6",(14,15),False),
    "F411VCT6_step_rs":("SPI5","PB1 PB0 PA12 PB8",None,False),
}


def fixture(path,key):
    mcu,mode,lang=key.split("_")
    port,layout,flow,locked=CASES[key]
    pads=layout.split()
    command("new",path,"minimal","--mcu","STM32"+mcu)
    hw=(path/"hardware.toml").read_text("utf8").split("devices =")[0].split("[pins]")[0]
    if locked and flow:
        # The 128 KiB starter minus a 32 KiB MPU app cannot contain this O0 kernel.
        # Both selected E densities have at least 256 KiB of internal flash.
        hw=hw.replace("flash_bytes = 131072","flash_bytes = 262144")
        need("flash_bytes = 262144" in hw,"extended offline layout")
    hw+="\n[pins]\n"+"".join(f'{p}="{port}_{sig}"\n'for p,sig in zip(pads,("CS","SCK","MISO","MOSI"),strict=True))
    hw+=f'\n[[devices]]\nname="{port}"\npins={json.dumps(pads)}\n'
    if mode=="irq":
        hw+=f"irq={80+int(port[-1])}\n"
    cfg=",event_irq=1" if mode=="irq" else ""
    if flow:
        cfg+=f",dma_rx=1,dma_tx=1,dma_rx_slot={flow[0]},dma_tx_slot={flow[1]}"
    hw+="settings={init=1,hw_cs=1,mode=1,divider=8,data_bits=16"+cfg+"}\n"
    rights='"read","write"'+(',"dma"' if flow else "")
    gr=f'  {{device="{port}",rights=[{rights}],exclusive=true}},'
    name="client."+lang
    sy=policy("extra_spi",name,gr,locked).replace("stack_bytes = 16384","stack_bytes = 4096")
    src=(C if lang=="c" else RS).replace("NUM_TARGETS","1").replace("SPI1",port)
    return {"hardware.toml":hw,"system.toml":sy,name:src}


def catalog():
    md=command("catalog")
    for c in md["profiles"]:
        name=c["mcu"]
        if c["driver"]!="f407":
            continue
        d=command("vendor","--mcu",name)["controllers"]
        need(("SPI4"in d)==name.startswith(("STM32F401V","STM32F411")),"SPI4 "+name)
        need(("SPI5"in d)==name.startswith("STM32F411"),"SPI5 "+name)
    dma={name:v["dma"]for name,v in md["adapters"].items()}
    need("SPI4_RX"not in dma["f407"] and "SPI5_TX"not in dma["f401"] and
         [13,4] in dma["f411"]["SPI4_RX"] and [13,4]not in dma["f401"]["SPI4_RX"] and
         dma["f401"]["SPI1_RX"]==dma["f407"]["SPI1_RX"],"wrong profile DMA advertisement")


def one(path,key):
    files=fixture(path,key)
    for n,s in files.items():
        (path/n).write_text(s,"utf8")
    command("validate",path)
    port,layout,flow,locked=CASES[key]
    raw=files["hardware.toml"]
    denied=[("data_bits=16","data_bits=12","legacy SPI")]
    if key=="F401VET6_dma_rs":
        denied+=[("dma_rx_slot=9","dma_rx_slot=13","unsupported DMA route"),
                 ("F401VE","F407VE","unsupported peripheral")]
    if "irq" in key:
        denied.append((f"irq={80+int(port[-1])}","irq=35","SS208"))
    if key=="F411CEU6_dma_c":
        denied.append(("PA11","PE5","SS"))
    for a,b,why in denied:
        need(a in raw,"invalid mutation")
        (path/"hardware.toml").write_text(raw.replace(a,b),"utf8")
        command("validate",path,reject=why)
    mutation=(("BURST_PLAN",[2,3,4,5],"DMA owner, slot, request or staging mismatch")
              if flow else ("IP_ROUTES",[0,4,8,12],"native instance route mismatch"))
    r=build(path,files,mutation)
    r.update(device=port,pins=layout.split(),dma_rx_tx=flow,negative=len(denied),
             offline_flash_kib=256 if locked and flow else 128)
    return r


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    catalog()
    suite(CASES,one,args.out,3)
