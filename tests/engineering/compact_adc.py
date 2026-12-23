"""ADC1 in real Armv6-M images. Includes ordered DMA, last channel, internal reference."""
import argparse
import json
from pathlib import Path

from arm_fixture import command, policy, build, suite, need
from scan_build import PADS, C, RUST

PROFILES = {
    "c031":("STM32C031C6T6",[22,17,10],3),
    "c071":("STM32C071RBT6",[4,1,10],5),
    "g071":("STM32G071RBT6",[15,3,13],0),
    "g071_dma":("STM32G071KBT6",[7,0,13],7),
}


def fixture(path,key):
    board=key.split("_")[0]
    part,ranks,slot=PROFILES[key]
    command("new",path,"minimal","--mcu",part)
    header=(path/"hardware.toml").read_text("utf8").split("devices =")[0].split("[pins]")[0]
    pins=[PADS[board]["ADC1"][0].split()[ch] for ch in ranks[:-1]]
    need("-" not in pins,key)
    roles=[f'{pad}="ADC1_IN{ch}"' for pad,ch in zip(pins,ranks[:-1],strict=True)]
    extra=',"dma"' if slot else ""
    grants=[f'    {{device="ADC1",first={ch},last={ch},rights=["read"{extra}],exclusive=true}}' for ch in ranks]
    timer=""
    options="sample_code=7"
    if board!="c031":
        options=f"sample_code=5,sample_ch{ranks[1]}={5 if slot else 1}"
    if slot:
        options+=f",dma_rx=1,dma_rx_slot={slot},trigger_tim=3"
        timer='[[devices]]\nname="TIM3"\nsettings={init=1,one_pulse=1,trgo=1,period_us=1000}\n'
        grants.append('    {device="TIM3",rights=["manage"],exclusive=true}')
    adc=f'[[devices]]\nname="ADC1"\npins={json.dumps(pins)}\nsettings={{init=1,scan=1,{options},vrefint=1,resolution=12}}\n'
    hw=header+"\n[pins]\n"+"\n".join(roles)+"\n\n"+adc+"\n"+timer
    app=RUST.replace("PRIMARY","ADC1")
    if not slot:
        app=app.replace("    let trigger=HANDLE_TIM3;\n","").replace("trigger.timer_run(true).is_err() || ","")
    code="client.c" if board=="c031" else "client.rs"
    system=policy("compact_adc",code,",\n".join(grants),False).replace("stack_bytes = 16384","stack_bytes = 2048")
    return {"hardware.toml":hw,"system.toml":system,code:C if board=="c031" else app}


def one(path,key):
    files=fixture(path,key)
    for name,text in files.items():
        (path/name).write_text(text,"utf8")
    command("validate",path)
    checks=[("scan=1,","","scan=1")]
    if key=="c031":
        checks.extend([('["PB12", "PB0"]','["PB0", "PB12"]',"monotone"),
                       ("sample_code=7","sample_code=6","sample times")])
    if key=="c071":
        checks.append(("sample_ch1=5","sample_ch1=6","sample times"))
    for before,after,error in checks:
        h=files["hardware.toml"]
        need(before in h,before)
        (path/"hardware.toml").write_text(h.replace(before,after),"utf8")
        command("validate",path,reject=error)
    (path/"hardware.toml").write_text(files["hardware.toml"],"utf8")
    offsets=[0,8,12,14,15,20,24,25,26,36,37,38,39]
    expected={i:("native instance route mismatch" if i<16 else "native instance parameters mismatch",) for i in offsets}
    table=("IP_ROUTES",offsets,expected) if key=="g071_dma" else None
    r=build(path,files,table)
    _,ranks,slot=PROFILES[key]
    r.update(channels=ranks,last_is_vrefint=True,rx_dma_slot=slot or None,tim3_trigger=bool(slot),rejected=len(checks))
    return r


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--out",type=Path)
    suite(list(PROFILES),one,parser.parse_args().out,3)
