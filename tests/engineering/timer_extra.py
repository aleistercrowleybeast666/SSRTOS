"""All additional native timers. No external load or probe."""
import argparse
import json
from pathlib import Path
from arm_fixture import build, command, device_source, policy, suite

CASES=("f407_standard","g474_standard","h743_standard","f407_protected","g474_protected","h743_protected")

def files(key):
    board,mode=key.split("_")
    active=mode=="protected"
    pins=[]
    instances=[]
    grants=[]
    names=[]
    def use(n, pads=(), options="prescaler=41, period_counts=65536", outputs=0, capture=0):
        name=f"TIM{n}"
        names.append(name)
        selected=[]
        for pair in pads:
            pad,channel=pair.split("/")
            selected.append(pad)
            pins.append(f'{pad}="{name}_CH{channel}"')
        instances.append(f'[[devices]]\nname="{name}"\npins={json.dumps(selected)}\nsettings={{init=1,{options}}}\n')
        grants.append(f'    {{device="{name}",rights=["read","manage","reset"],exclusive=true}}')
        for idx in range(1,5):
            if (outputs|capture)&(1<<(idx-1)):
                right="write" if outputs&(1<<(idx-1)) else "read"
                grants.append(f'    {{device="{name}",rights=["{right}"],first={idx},last={idx},exclusive=true}}')
    if not active:
        use(5,["PA0/1"],"pwm=1, active_low=1, counter_mode=4, prescaler=7, period_counts=100001",1)
    use(6)
    use(7,options="period_us=10")
    if board=="f407":
        use(9,["PE5/1","PE6/2"],"capture=1,compare=2",2,1)
        use(10,["PB8/1"],"pwm=1",1)
        use(11,["PB9/1"],"compare=1",1)
    if board in ("f407","h743"):
        use(12,["PB14/1","PB15/2"],"pwm=3,one_pulse=1",3)
        use(13,["PA6/1"],"capture=1",0,1)
        use(14,["PA7/1"],"compare=1",1)
    if board in ("g474","h743"):
        use(15,["PA2/1","PA1/1N","PA3/2"],"pwm=3, complementary=1, deadtime_ticks=1008, repetition=99, n_active_low=1, active_low=1",3)
        use(16,["PB8/1","PB6/1N"],"pwm=1, complementary=1, deadtime_ticks=256, clock_divider=2",1)
        use(17,["PB9/1","PB7/1N"],"pwm=1, complementary=1, deadtime_ticks=128, clock_divider=4",1)
    if board=="g474":
        use(20,["PB2/1","PC2/2","PC8/3"],"capture=3, pwm=4, counter_mode=1, prescaler=4, period_counts=31",4,3)
    code="""#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    const SsId list[] = { DEVICES };
    for (unsigned int i = 0; i < sizeof(list)/sizeof(list[0]); ++i)
    {
        uint32_t sample = 0;
        if (ss_driver_timer_read(list[i], &sample) != SS_OK) { return; }
        if (ss_driver_timer_run(list[i], 0u) != SS_OK) { return; }
    }
}
""".replace("DEVICES",", ".join("SS_DEVICE_"+n for n in names))
    hw=device_source(board)+"\n[pins]\n"+"\n".join(pins)+"\n"+"\n".join(instances)
    sys=policy("timers","core.c",",\n".join(grants),active).replace("stack_bytes = 16384","stack_bytes = 4096")
    return {"hardware.toml":hw,"system.toml":sys,"core.c":code},names

def one(path,key):
    payload,names=files(key)
    protected="protected" in key
    if protected:
        path.mkdir()
        for f,s in payload.items():(path/f).write_text(s,"utf8")
        with (path/"hardware.toml").open("a",encoding="utf8") as fd:
            fd.write('\n[[devices]]\nname="TIM5"\nsettings={init=1}\n')
        command("validate",path,reject="Protected reserves TIM5")
    table=None
    if key=="g474_standard":
        table=("IP_ROUTES",[n*40+i for n in range(len(names)) for i in (20,24,28,32,36)],"native instance parameters mismatch")
    result=build(path,payload,table,record=key=="h743_protected")
    result.update(controllers=names,reserved_test=protected)
    return result

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(CASES,one,args.out,3)
