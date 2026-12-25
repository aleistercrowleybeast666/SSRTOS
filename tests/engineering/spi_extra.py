"""Package-dependent SPI4 and SPI6 routes, alternate functions and DMA limits."""
import argparse,json,re,tomllib
from pathlib import Path
import bus_build,multics_build
from arm_fixture import build,command,device_source,policy,suite

variants=tomllib.loads((bus_build.ROOT/"platform/stm32/variants.toml").read_text("utf8"))

def package(hw,code):
    value=variants[code[:4].lower()]["packages"][code[4]]
    return re.sub(r'LQFP[0-9]+',value,hw)

def fixture(key):
    code,method,lang=key.split("_")
    g4=code.startswith("G")
    family="g474" if g4 else "h743"
    mcu="STM32"+code+"T6"
    port,irq=("SPI4",84) if g4 else ("SPI6",86)
    af=1 if code in ("G474QE","H743VI") else 0
    pins=[i.split('.')[0] for i in bus_build.PADS[family][port][af].split()]
    mapping="\n".join(f'{p}="{port}_{s}"' for p,s in zip(pins,["CS","SCK","MISO","MOSI"],strict=True))
    dma=method=="dma"
    extra=",dma_rx=1,dma_tx=1" if dma else ",event_irq=1" if method=="irq" else ""
    hw=re.sub("STM32[A-Z0-9]+",mcu,device_source(family))+f"""
[pins]
{mapping}
[[devices]]
name="{port}"
pins={json.dumps(pins)}
{'irq='+str(irq) if method=='irq' else ''}
settings={{init=1, hw_cs=1, data_bits=16{extra}}}
"""
    rights='"read","write"'+(',"dma"' if dma else '')
    grants=f'  {{device="{port}",rights=[{rights}],exclusive=true}},'
    name="client."+lang
    sys=policy("spi_extra",name,grants,method!="step" and code!="G474ME").replace("stack_bytes = 16384","stack_bytes = 4096")
    stub=multics_build.C if lang=="c" else multics_build.RS
    return {"hardware.toml":package(hw,code),"system.toml":sys,name:stub.replace("SPI1",port).replace("NUM_TARGETS","1")}

def one(path,key):
    files=fixture(key)
    table=None
    negative=0
    if key.startswith("G474ME") or key.startswith("H743VI"):
        path.mkdir()
        g4=key.startswith("G474ME")
        for n,s in files.items():(path/n).write_text(s,"utf8")
        for old,new,why in [("data_bits=16","data_bits=17","frame width"),*(
             [("G474ME","G474RE","unsupported peripheral"),("G474ME","G474CE","unsupported peripheral")] if g4 else [])]:
            text=files["hardware.toml"].replace(old,new)
            if new.startswith("G474"):text=package(text,new)
            (path/"hardware.toml").write_text(text,"utf8")
            command("validate",path,reject=why)
            negative+=1
        if g4:
            table=("BURST_PLAN",[2,3,4,5],"DMA owner, slot, request or staging mismatch")
        else:
            for n,s in fixture("H743VI_dma_c").items():(path/n).write_text(s,"utf8")
            command("validate",path,reject="unsupported DMA route SPI6")
            negative+=1
            table=("IP_ROUTES",[0,4,8,12,13,14,15],"native instance route mismatch")
    r=build(path,files,table,record=bool(table))
    r["negative"]=negative
    return r

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(["G474ME_dma_c","H743VI_step_c","G474QE_irq_rs","H743ZI_irq_rs","G474VE_dma_rs"],one,p.parse_args().out,3)
