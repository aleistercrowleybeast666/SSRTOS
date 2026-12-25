"""Retarget the stock templates. Keep USB identifiers unset. No probe access."""
import argparse
from pathlib import Path
import tomllib

from arm_fixture import ROOT, build, command, need, suite
import otg_ioc

COMPACT = ("STM32C031C4T6", "STM32C071F8P6", "STM32G071C6T6", "STM32F103C8T6")
CASES = {t+"_"+m:(t,m) for t in ("rust_app","mixed","components","bus") for m in COMPACT}
CASES.update({f"cdc_{m}":("usb_cdc",m) for m in ("STM32C071F8P6","STM32G474CBT6")})
CASES.update({f"{t}_{tag}":(t,tag) for t in ("rust_app","mixed","usb_cdc")
              for tag in (("c071","h743","f407") if t=="usb_cdc" else ("c071",))})


def one(path,key):
    t,m=CASES[key]
    rejected=0
    args=["new",path,t]
    if m.startswith("STM32"):
        args.extend(["--mcu",m])
        if m in COMPACT and t=="bus":
            for denied in ("services","protected_app","control_loop"):
                command("new",path,denied,"--mcu",m,reject="SS015")
                rejected+=1
    else:
        if m=="c071":
            src=ROOT/"tests/host/fixtures/c071-usb.ioc"
            options=[]
        else:
            src,options=otg_ioc.prepare(path.parent,m)
        args+=["--ioc",src,*options]
        if t=="usb_cdc":
            command(*args,reject="SS622")
            rejected+=1
        args+=["--enable","USB"]
        plan=command("assess",src,*options,"--enable","USB")["standard"]["templates"][t]
        need(plan["status"]=="PASS",str(plan))
    preview=command(*args,"--preview")
    need(not path.exists(),"non-passive preview")
    command(*args,"--review",preview["review"])
    sys=tomllib.loads((path/"system.toml").read_text("utf8"))
    if not m.startswith("STM32"):
        need({a["name"]:a["permissions"] for a in sys["apps"]}==plan["grants"],"grant mismatch")
    for a in sys["apps"]:
        for source in a["sources"]:
            need((path/source).read_bytes()==(ROOT/"examples"/t/source).read_bytes(),"source drift")
    if t=="usb_cdc":
        need(sys["apps"][0]["libraries"]==["usb"] and "CDC_VID 0u" in (path/"client.c").read_text("utf8"),
             "stock CDC fixture")
    result=build(path,{})
    result.update(rejections=rejected,template=t,generated_from="mcu" if m.startswith("STM32") else "ioc")
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(CASES,one,p.parse_args().out,3)
