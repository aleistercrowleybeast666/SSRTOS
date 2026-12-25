import os,tempfile,subprocess,json
from pathlib import Path
import argparse

parser=argparse.ArgumentParser(description="Build the CDC template with only its copied CLI, SDK and declared host toolchain.")
parser.add_argument("--cli",type=Path,default=Path("target/debug/ss.exe"))
parser.add_argument("--out",type=Path)
args=parser.parse_args()
def check(ok,why):
    if not ok:raise ValueError(why)

def call(cmd,env):
    p=subprocess.run([str(cmd[0]),*cmd[1:],"--json"],cwd=cmd[2].parent,env=env,capture_output=True)
    if p.returncode:raise ValueError(p.stdout.decode('utf8','replace')[:870],p.stderr.decode('utf8','replace')[:210])
    return json.loads(p.stdout)["data"]
env={**os.environ}
env.pop("SSRTOS_PROJECT_MODE",None)
with tempfile.TemporaryDirectory(prefix='SS CDC 离线 ') as loc:
    d=Path(loc)
    p=d/"USB 空格"
    a=call([args.cli.resolve(strict=True),"new",p,"usb_cdc","--embed-sdk"],env)
    print(a["mode"],a["mcu"])
    root=p/"ssrtos"
    need=["docs/USB.md","docs/API.md","LICENSE","sdk/c/include/ss_usb_cdc.h","service/extensions/adapter/cdc.rs","registry","dist/ss.exe"]
    for f in need:check((root/f).exists(),f)
    env.pop("SSRTOS_SDK",None)
    env['CARGO_HOME']=str(d/"empty")
    env['CARGO_NET_OFFLINE']="true"
    cc=p/"client.c"
    cc.write_text(cc.read_text('utf8').replace("CDC_VID 0u","CDC_VID 0x1209u").replace("CDC_PID 0u","CDC_PID 1u"),encoding='utf8')
    sys=p/"system.toml"
    sys.write_text(sys.read_text('utf8').replace("lto = false","lto = true"),encoding='utf8')
    report={"schema":1,"name":"usb_cdc","mcu":a["mcu"],"mode":a["mode"],"lto":True,
         "cargo_network":False,"cache":"empty-on-entry","requires":need,"hardware":"UNKNOWN"}
    for action in ("build","verify"):
        obj=call([root/"dist/ss.exe",action,p],env)
        print(action,obj.get("flash_programmed"),obj.get("verification",{}).get("status"))
        check(obj["verification"]["status"]=="PASS",action)
        report[action]=obj["verification"]["status"]
        if action=="build":report["flash"]=obj["flash_programmed"]
        else:report["elf"]=obj["elf_sha256"]
    if args.out:
        with args.out.open("x",encoding="utf8",newline="\n") as h:
            json.dump(report,h,indent=2,sort_keys=True)
            h.write("\n")
