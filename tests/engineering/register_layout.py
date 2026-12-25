"""Check layout against local CMSIS twice, using both the importer and the ARM compiler."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools/stm32"))
import silicon
from inventory import require
from cmsis import Header


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inspect(name,model,part):
    path=Path(part["header"])
    header=Header(path)
    count=silicon.compare(name,model,header)
    layouts=silicon.registers()
    checks=["#include <stddef.h>",f'#include "{path.name}"']
    for dev in model["instances"]:
        ip=silicon.route(model,dev)["ip"]
        for reg,offset in layouts.get(ip,{}).items():
            checks.append(f'_Static_assert(offsetof(__typeof__(*{dev}), {reg}) == {offset}, "{dev}.{reg}");')
    flags=["arm-none-eabi-gcc","-mthumb","-mcpu="+model["cpu"],"-std=gnu11","-ffreestanding",
           "-fsyntax-only","-I",part["core"],"-I",part["cmsis"],"-x","c","-"]
    def build(source):
        return subprocess.run(flags,cwd=ROOT,input="\n".join(source).encode(),capture_output=True,timeout=60)
    r=build(checks)
    require(r.returncode==0,r.stderr.decode("utf8","replace")[-520:])
    result=dict(header_sha256=digest(path),routes=count,offset_checks=len(checks)-2,importer="PASS",gcc="PASS")
    if name=="h743":
        rejected=[]
        for reg,old in (("SR",16),("IFCR",20)):
            wrong=silicon.registers()
            wrong["spi3"][reg]=old
            with patch.object(silicon,"registers",return_value=wrong):
                try:
                    silicon.compare(name,model,header)
                except ValueError as error:
                    require("SPI" in str(error) and "."+reg+" " in str(error),str(error))
                else:
                    raise ValueError("importer accepted old "+reg)
            bad=[*checks,f'_Static_assert(offsetof(__typeof__(*SPI1), {reg}) == {old}, "SPI1.{reg}");']
            r=build(bad)
            require(r.returncode!=0 and ("SPI1."+reg).encode() in r.stderr,"compiler accepted old "+reg)
            rejected.append(dict(reg=reg,old=old,current=layouts["spi3"][reg],importer_rejected=True,gcc_rejected=True))
        result["replay"]=rejected
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local",type=Path,required=True)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    parts=json.loads(args.local.read_bytes())["parts"]
    records={name:inspect(name,model,parts[name.upper()]) for name,model in silicon.load().items()}
    data=dict(scope="local CMSIS layout only",layout=digest(silicon.LAYOUT),silicon=digest(silicon.CONFIG),
              gcc=subprocess.check_output(["arm-none-eabi-gcc","-dumpfullversion"],text=True).strip(),profiles=records)
    if args.out:
        with args.out.open("x",encoding="utf8",newline="\n") as handle:
            handle.write(json.dumps(data,indent=2,sort_keys=True)+"\n")
    print("PASS",sum(r["offset_checks"] for r in records.values()),"layout checks in importer and ARM GCC")
    print("PASS H743 obsolete status and W1C offsets rejected by both methods")
