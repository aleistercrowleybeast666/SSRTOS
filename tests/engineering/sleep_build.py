"""Compile startup sleep policies, check full device clocks and bind writes to the ELF."""
import argparse
from pathlib import Path

from arm_fixture import command, build, suite, need
from bus_build import fixture

PARTS={"f401":"F401RET6","f411":"F411RET6","c031":"C031C6T6","c071":"C071KBT6","g071":"G071KBT6"}

def one(path, key):
    board, mode = key.split("_")
    if board in PARTS:
        command("new",path,"minimal","--mcu","STM32"+PARTS[board])
        files={"hardware.toml":(path/"hardware.toml").read_text("utf8")}
        active=[]
    else:
        files,active=fixture(board,mode=="protected")
    path.mkdir(exist_ok=True)
    for name,data in files.items():
        (path/name).write_text(data,"utf8")
    target=path/"hardware.toml"
    hw=files["hardware.toml"]+"\n[sleep_clocks]\ngate_unused=true\n"
    bad=['gate=["FLASH"]','keep=["USART1","USART1"]','keep=["USART1"]\ngate=["USART1"]']
    if active:
        bad.extend(['gate=["TIM5"]','gate=["I2C1"]'])
    for setting in bad:
        target.write_text(hw+setting+"\n","utf8")
        command("validate",path,reject="sleep_clocks")
    files["hardware.toml"]=hw+'keep=["USART1"]\n'
    target.write_text(files["hardware.toml"],"utf8")
    command("validate",path)
    result=build(path,files,("CLOCK_STEPS",[0,4,8],"clock table differs from resolved platform"))
    if active:
        plan=command("platform",path)["sleep_clocks"]
        need(set(active+["TIM5","USART1"]).issubset(plan["keep"]), plan)
        need(plan["gate"] and not set(plan["gate"]).intersection(plan["keep"]),plan)
        result["sleep"]=plan
    result["negative"]=len(bad)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    suite(["h743_protected","g474_protected","f407_standard"]+
          [name+"_standard" for name in PARTS],one,args.out,3)
