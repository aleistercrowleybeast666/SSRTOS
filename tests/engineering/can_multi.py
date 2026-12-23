"""Separate bxCAN/FDCAN owners, mixed policies, sparse peripherals and shared resources. No hardware."""
import argparse
import json
from pathlib import Path
from arm_fixture import ROOT, build, command, device_source, need, policy, suite

# Slot order deliberately differs from the physical controller numbers.
CASES={
    "f103_standard": (1,),
    "f405_standard": (2,),
    "f407_standard": (2,1),
    "f407_protected": (1,2),
    "g474_standard": (3,2,1),
    "g474_protected": (2,1,3),
    "h743_standard": (2,1),
    "h743_protected": (1,2),
}

def model(key):
    board,mode=key.split("_")
    slots=CASES[key]
    protected=mode=="protected"
    hw=device_source("f407" if board=="f405" else board)
    if board=="f405":
        hw=hw.replace("STM32F407VET6","STM32F405RGT6").replace("LQFP100","LQFP64").replace("524288","1048576")
    fd=board in ("g474","h743")
    prefix="FDCAN" if fd else "CAN"
    frame=50*len(slots)
    code=(ROOT/"examples/can_tickets/echo.c").read_text("utf8")
    entries=[]
    pads=[]
    sources={}
    config=""
    for idx,slot in enumerate(slots):
        name=f"{prefix}{slot}"
        rx,tx=("PA11","PA12") if board=="f103" else [("PB8","PB9"),("PB5","PB6"),("PA8","PA15")][slot-1]
        external=not protected
        connections=[rx,tx] if external else ([] if fd else [rx])
        pads.extend(f'{pad} = "{name}_{letter}"' for pad,letter in zip(connections,("RX","TX")))
        extra=", fd=1, brs=1, data_bitrate=2000000" if fd else ""
        txmode=["tx_mode=1","tx_mode=2, retry_limit=1","tx_mode=0"][slot-1]
        entries.append(f"""
[[devices]]
name = "{name}"
pins = {json.dumps(connections)}
settings = {{ init=1, external={int(external)}, {txmode}, rx_id=0x123, rx2_id=0x80012345{extra} }}
""")
        grants=f"""
    {{ device = "{name}", rights = ["read","write"], first = 0x123, last = 0x123, exclusive = true }},
    {{ device = "{name}", rights = ["read","write"], first = 0x80012345, last = 0x80012345, exclusive = true }},
    {{ device = "{name}", rights = ["reset"], first = 0, last = 0, exclusive = true }}"""
        src=f"echo{slot}.c"
        sources[src]=code.replace("Echo_Run",f"Echo{slot}_Run").replace("SS_DEVICE_CAN1",f"SS_DEVICE_{name}").replace("Internal loopback only.","Offline build fixture.")
        sys=policy("multi_can",src,grants,protected)
        system,app=sys.split("[[apps]]")
        if not idx:
            config=system.replace("frame_ticks = 50",f"frame_ticks = {frame}")
        for keyname in ("replenish_ticks","period_ticks","deadline_ticks"):
            app=app.replace(keyname+" = 50",f"{keyname} = {frame}")
        app=app.replace("stack_bytes = 16384","stack_bytes = 4096").replace("ram_bytes = 32768","ram_bytes = 8192")
        app=app.replace("start_ticks = 0",f"start_ticks = {idx*50}").replace("client",f"client{slot}")
        config+="[[apps]]"+app.replace("Client_Run",f"Echo{slot}_Run")+"\n"
    return {"system.toml":config,"hardware.toml":hw+"\n[pins]\n"+"\n".join(pads)+"\n"+"".join(entries),**sources}

def one(path,key):
    files=model(key)
    if key=="f407_protected":
        path.mkdir()
        for name,text in files.items():
            (path/name).write_text(text,"utf8")
        hw=files["hardware.toml"]
        for old,new,reason in [
            (", tx_mode=1, rx_id=0x123, rx2_id=0x80012345","","ticketed configuration"),
            ("tx_mode=2, retry_limit=1","tx_mode=1, retry_limit=1","retry_limit"),
            ("rx_id=0x123, rx2_id=0x80012345 }\n\n","rx_id=0x124, rx2_id=0x80012345 }\n\n","cover every accepted"),
        ]:
            need(old in hw,old)
            (path/"hardware.toml").write_text(hw.replace(old,new),"utf8")
            command("validate",path,reject=reason)
        (path/"hardware.toml").write_text(hw,"utf8")
        (path/"system.toml").write_text(files["system.toml"].replace('device = "CAN2"','device = "CAN1"'),"utf8")
        command("validate",path,reject="exclusive")
    table=("CAN_PLAN",range(0,len(CASES[key])*64,4),"CAN controller policy or timing mismatch") if key in ("g474_protected","f407_standard") else None
    report=build(path,files,table,record=key=="h743_protected")
    report.update(physical_order=CASES[key],owners=len(CASES[key]),negative=4 if key=="f407_protected" else 0)
    return report

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(CASES,one,args.out,3)
