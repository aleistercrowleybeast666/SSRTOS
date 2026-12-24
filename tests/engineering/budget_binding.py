"""Actual ARM vector binding, resource exclusivity and feature selection. No probes."""
import argparse
import json
from pathlib import Path
import subprocess
from arm_fixture import build, command, need, suite, alter, VERIFY, ROOT
from variant_build import prepare, PARTS


def check_binding(path,timer):
    out=path/".ss/build"
    image=json.loads((out/"image.json").read_bytes())
    meter=image["time_enforcement"]
    irq={"TIM5":50,"TIM2":28}[timer]
    need(meter["source"]==timer+"_CH1" and meter["irq"]==irq
         and meter["unit_counts"]==16000 and meter["forced_compare_vector"]
         and meter["hardware_status"]=="UNKNOWN" and meter["proven_stop_bound"] is None,meter)
    log=out/"commands.json"
    calls=json.loads(log.read_bytes())
    feature='feature="budget-tim2"'
    plat=[c for c in calls if c and c[0]=="rustc" and "ss_stm32" in c]
    need(len(plat)==1 and (feature in plat[0])==(irq==28), "wrong compare implementation")
    need(any(f"-DSS_BUDGET_IRQ={irq}" in c for c in calls),"wrong vector")
    before=log.read_bytes()
    try:
        if irq==28:
            plat[0].remove(feature)
        else:
            plat[0].extend(["--cfg",feature])
        log.write_text(json.dumps(calls),"utf8")
        command("verify",path,reject="SS4")
    finally:
        log.write_bytes(before)
    clean={k:(out/k).read_bytes() for k in ("firmware.elf","firmware.hex","firmware.bin")}
    try:
        alter(out,clean["firmware.elf"],"ss_arch_vectors",4*(16+28),exchange=(4*(50-28),4))
        p=subprocess.run([VERIFY,path],cwd=ROOT,capture_output=True,timeout=60)
        need(p.returncode and b"unexpected interrupt vector" in p.stderr,p.stderr[:240])
    finally:
        for k,v in clean.items():
            (out/k).write_bytes(v)
    return dict(source=meter["source"],irq=irq,unit_counts=meter["unit_counts"],
                swapped_vectors_rejected=True,changed_platform_flag_rejected=True)


def one(path,part):
    spec=PARTS[part]
    timer=spec["timer"]
    files=prepare(path,part,True)
    hw=files["hardware.toml"]
    (path/"system.toml").write_text(files["system.toml"],"utf8")
    irq={"TIM2":28,"TIM5":50}[timer]
    for collision in (f'name="{timer}"', f'name="TIM3"\nirq={irq}'):
        (path/"hardware.toml").write_text(hw+f"\n[[devices]]\n{collision}\n","utf8")
        command("validate",path,reject=f"Protected reserves {timer} and IRQ {irq}")
    result=build(path,files)
    result.update(check_binding(path,timer),compare_conflicts_rejected=2)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--parts",nargs="+",default=["STM32G491RCT6","STM32G471RET6","STM32G4A1RET6","STM32G474RET6"])
    args=parser.parse_args()
    suite(args.parts,one,args.out,args.jobs)
