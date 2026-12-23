"""Static and linked checks for native 12-bit DAC routes. No probes or analog measurements."""
import argparse
from pathlib import Path
from arm_fixture import build, command, device_source, need, policy, suite

CASES=("f407_single","g474_standard","h743_standard","f407_protected","g474_protected","h743_protected")

def fixture(key):
    board,mode=key.split("_")
    single=mode=="single"
    name="DAC" if board=="f407" else "DAC1"
    hardware=device_source(board)+f'\n[pins]\nPA4 = "{name}_OUT1"\n'
    if not single:
        hardware+=f'PA5 = "{name}_OUT2"\n'
    if board=="g474":
        hardware+='PA6 = "DAC2_OUT1"\n'
    pins='"PA4"' if single else '"PA4","PA5"'
    end=1 if single else 2
    opts="" if single else ", initial2=4095, unbuffered_mask=2, reset_on_stop=1"
    hardware+=f"""
[[devices]]
name = "{name}"
pins = [{pins}]
settings = {{ init=1{opts} }}
"""
    row='    {{ device = "{}", rights = ["write"], first = 1, last = {}, exclusive = true }}'
    grants=[row.format(name,end)]
    code=f"""#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{{
    if (ss_driver_dac_write(SS_DEVICE_{name}, 1u, 4095u) != SS_OK) {{ return; }}
"""
    if not single:
        code+=f'    if (ss_driver_dac_write_pair(SS_DEVICE_{name}, 1u, 2u) != SS_OK) {{ return; }}\n'
    if board=="g474":
        for n,size,cfg in [(2,1,'pins=["PA6"]\nsettings={init=1}'),(3,2,"settings={init=1, internal_mask=3}"),
                           (4,1,"settings={init=1, internal_mask=1, initial1=12, reset_on_stop=1}")]:
            hardware+=f'\n[[devices]]\nname="DAC{n}"\n{cfg}\n'
            grants.append(row.format("DAC"+str(n),size))
            code+=f'    if (ss_driver_dac_write(SS_DEVICE_DAC{n}, {size}u, 21u) != SS_OK) {{ return; }}\n'
    code+="}\n"
    file="client.c"
    if board=="h743":
        file="client.rs"
        code="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run() {
    if HANDLE_DAC1.dac(2, 45).is_ok() {let _ = HANDLE_DAC1.dac_pair(400, 3400);}
}
"""
    return {"hardware.toml":hardware, "system.toml":policy("bench_dac",file,",\n".join(grants),mode=="protected"),file:code}

def one(path,key):
    files=fixture(key)
    tests=[]
    if key=="g474_standard":
        tests=[("hardware.toml","initial2=4095","initial2=4096","12-bit"),
               ("hardware.toml","internal_mask=3","internal_mask=4","implemented channel"),
               ("hardware.toml","unbuffered_mask=2","unbuffered_mask=2, internal_mask=2","Buffered"),
               ("system.toml","exclusive = true","exclusive = false","exclusive"),
               ("system.toml",'device = "DAC2", rights = ["write"], first = 1, last = 1',
                'device = "DAC2", rights = ["write"], first = 1, last = 2',"write-only"),
               ("system.toml",'rights = ["write"]','rights = ["read"]',"write grant")]
    if key=="f407_single":
        tests=[("hardware.toml","init=1","init=1, internal_mask=1","G4/H7"),
               ("system.toml","last = 1","last = 2","write-only")]
    if tests:
        path.mkdir()
        for name,content in files.items():
            (path/name).write_text(content,"utf8")
        for name,before,after,reason in tests:
            need(before in files[name],before)
            (path/name).write_text(files[name].replace(before,after,1),"utf8")
            command("validate",path,reject=reason)
            (path/name).write_text(files[name],"utf8")
    mutate=None
    if key=="g474_standard":
        offsets={off:("native instance route mismatch" if off%40 <16 else "native instance parameters mismatch",)
                 for off in range(0,4*40,4)}
        mutate=("IP_ROUTES",offsets,offsets)
    result=build(path,files,mutate,record=key=="h743_protected")
    result["negative"]=len(tests)
    return result

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(CASES,one,args.out,3)
