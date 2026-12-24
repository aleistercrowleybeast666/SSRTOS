"""Check the MPU image budget against real ARM link failures. Never flash."""
from pathlib import Path
import argparse
import json
import subprocess

from arm_fixture import EXE, build, command, need, sha, suite
from frames_build import inputs


def one(path,key):
    files = inputs(path,"f407_dma")[0]
    hw = files["hardware.toml"]
    if key == "ram":
        hw = hw.replace("ram_bytes = 131072","ram_bytes = 65536").replace("frame_bytes=511","frame_bytes=4096")
        field = "ram_bytes"
        reason = "kernel RAM or interrupt stack overflow"
    else:
        hw = hw.replace("flash_bytes = 524288",f"flash_bytes = {131072 if key=='flash' else 262144}")
        field = "flash_bytes"
        reason = "kernel flash overlaps application"
    need(hw!=files["hardware.toml"],"fixture change")
    files["hardware.toml"] = hw
    path.mkdir()
    for name,text in files.items():
        (path/name).write_text(text,"utf8",newline="\n")
    before = {name:sha(path/name) for name in files}
    preview = command("assess",path)
    b = preview["memory_limits"]
    need(b["flash_nominal"]==524288 and b["exception_stack"]==16384 and
         b["kernel_flash"]+b["padding_flash"]+b["application_flash"]==b["flash_limit"] and
         b["kernel_ram"]+b["padding_ram"]+b["application_ram"]+b["exception_stack"]==b["ram_limit"],b)
    if key=="reviewed":
        result = build(path,files)
        result.update(memory_limits=b)
        return result
    process = subprocess.run([EXE,"build",path,"--json"],capture_output=True, timeout=400)
    r = json.loads(process.stdout)
    d = r.get("diagnostic") or {}
    need(process.returncode and not r["ok"] and r["code"]=="SS503" and d.get("layout")==b and
         d.get("field")==field and d.get("file")=="hardware.toml" and reason in d.get("message",""),str(r)[:850])
    need(before == {name:sha(path/name) for name in files}, "inputs changed")
    need(command("assess",path)["artifact"]["status"]!="PASS","failed image qualified")
    print("PASS",key,"rejected at link",field,b[field.split("_")[0]+"_limit"])
    return dict(memory_limits=b, rejected="SS503", field=field,reason=reason,inputs=before,
                unchanged=True, hardware="UNKNOWN")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["flash","ram","reviewed"],one,args.out,3)
