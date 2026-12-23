"""Native G4 and H7 LPTIM alarm API, plans and grants. Offline only."""
import argparse
import json
from pathlib import Path
import re
import tomllib
from arm_fixture import build, command, device_source, need, policy, suite, tamper
from clock_build import preview

C="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_comm.h"

void Client_Run(void)
{
    const SsId alarm = SS_DEVICE_LPTIM1;
    SsLptimSample sample;
    uint32_t events = 0u;
    if (ss_driver_lptim_sample(alarm, &sample) != SS_OK) { return; }
    if (ss_driver_lptim_start(alarm, 0u, SS_LPTIM_NOTIFY, 400u) != SS_OK) { return; }
    (void)ss_comm_notify_wait(300u);
    (void)ss_comm_notify_take_try();
    if (ss_driver_lptim_take(alarm, &events) != SS_OK) {
        (void)ss_driver_lptim_cancel(alarm);
    }
}
"""
RUST="""#![no_std]
#[no_mangle]
pub extern "C" fn Client_Run() {
    for id in 0..NUM {
        let d=ss::driver::Device(id);
        if let Ok(cfg)=d.lptim_sample(){
            if d.lptim_start(cfg.default_counts, ss::driver::LPTIM_PERIODIC, 500).is_ok(){
                let _=ss::sleep(100);
                let _=d.lptim_take();
                let _=d.lptim_cancel();
            }
        }
    }
}
"""
def fixture(key):
    board,ext,kind=key.split("_")
    hw=device_source(board)
    locked=kind=="p"
    irqs=[49] if board=="g474" else [93,138,139,140,141]
    hz=[16000000] if board=="g474" else [64000000]*5
    if kind!="idle":
        mcu=tomllib.loads(hw)["mcu"]
        if board=="g474":
            hz=[32000]
            plan=preview(mcu,dict(source="PLL_HSI",cpu_hz=170000000,peripheral_hz={"LPTIM1":32000}),"solve")
        else:
            supplied={"LPTIM1":"LSI","LPTIM2":"LSE","LPTIM345":"PLL3R"}
            hz=[32000,32768,16000000,16000000,16000000]
            plan=preview(mcu,dict(source="PLL_HSI",cpu_hz=400000000,options=dict(confirm_ldo=True,lse_hz=32768,
                    pll3=dict(m=16,n=60,p=10,q=5,r=15),kernels=supplied)),"solve")
        hw=re.sub(r"(?m)^cpu_hz\s*=.*$","",hw)+plan["toml"]
    grants=[]
    for i,irq in enumerate(irqs,1):
        hw+=f"""
[[devices]]
name = "LPTIM{i}"
irq = {irq}
settings = {{ init=1, prescaler=8, counts=16000 }}
"""
        grants.append(f'  {{device="LPTIM{i}",first=0,last=0,rights=["read","write"],exclusive=true}},')
    source="client."+ext
    sy=policy("lp_"+key,source,"\n".join(grants),locked).replace("16384","4096, notify = true")
    if kind=="idle":
        sy=sy.replace("tick_hz = 1000","tick_hz = 1000\ntickless=true")
    return {"hardware.toml":hw, "system.toml":sy,source:C if ext=="c" else RUST.replace("NUM",str(len(irqs)))},hz

def negatives(path,files):
    path.mkdir()
    for k,v in files.items():
        (path/k).write_text(v,"utf8")
    h="hardware.toml"
    s="system.toml"
    cases=[
        (h,"irq = 138","irq = 99","IRQ"),
        (h,"irq = 138","","its IRQ"),
        (h,"prescaler=8","prescaler=3","power-of-two"),
        (h,"prescaler=8","prescaler=256","power-of-two"),
        (h,"counts=16000","counts=65537","counts"),
        (h,"counts=16000","counts=1","counts"),
        (s,"exclusive=true","exclusive=false","exclusive"),
        (s,"last=0","last=1","endpoint 0"),
        (s,'"read","write"','"write"',"exclusive"),
        (h,'LPTIM345 = "PLL3R"','LPTIM345 = "PLL3R"\nLPTIM3 = "LSI"',"conflicting"),
    ]
    for n,a,b,e in cases:
        need(a in files[n],(a,files[n][:500]))
        (path/n).write_text(files[n].replace(a,b,1),"utf8")
        command("validate",path,reject=e)
        (path/n).write_text(files[n],"utf8")
    return len(cases)

def check(path,key):
    files,hz=fixture(key)
    first=key=="h743_rs_s"
    count=negatives(path,files) if first else 0
    table=("LP_VECTORS",range(15),"LPTIM wake vector") if first else None
    row=build(path,files,table,record=first)
    routes=json.loads((path/".ss/build/devices.json").read_bytes())
    plans=[d["route"]["words"] for d in routes]
    need([p[0] for p in plans]==hz and all(p[1]==8 and p[3]>=2 and p[4]==16000 and
        p[5]==int(not key.endswith("_idle")) for p in plans),plans)
    more=tamper(path,"IP_ROUTES",[16,20,24,28,32,36],"native instance parameters") if first else 0
    row.update(negative=count,words=plans,plan_mutations=more)
    return row

CASES=("g474_c_s","h743_rs_s","g474_rs_idle","h743_c_p","g474_rs_p","h743_rs_idle")
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(CASES,check,args.out,jobs=3)
