"""Offline inventory of project copies. Prints aggregates only, never private file names."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from arm_fixture import EXE, sha, command, need

OPTIONS={"STM32F103C8T6":["--hse-hz","8000000"],"STM32F407VET6":["--vdd-min-mv","2700"],"STM32H743ZGT6":["--ldo"]}


def inventory(files):
    counts=Counter()
    for file in files:
        raw=file.read_text(encoding="utf-8-sig")
        match=re.search(r"(?m)^Mcu.CPN=(STM32[A-Za-z0-9]{7,12})$",raw)
        mcu=match.group(1) if match else "unlisted"
        base=command("assess",file)
        conditional=command("assess",file,*OPTIONS[mcu]) if mcu in OPTIONS else base
        need(conditional["protected_evidence"]["status"]!="PASS" and conditional["physical"]["status"]=="UNKNOWN" and
             conditional["artifact"]["status"]=="UNKNOWN" and not conditional["automatic_fallback"],"scope error")
        def key(d,side):
            return d[side].get("starter",{}).get("status","UNKNOWN")
        counts[(mcu,conditional["recognized"],conditional["adapter"],base.get("clock",{}).get("status","UNKNOWN"),
                conditional.get("clock",{}).get("status","UNKNOWN"),key(conditional,"standard"),key(conditional,"protected"),
                len(conditional.get("unmapped") or []),tuple(conditional.get("manual_import") or []),
                len(conditional["unresolved_ip"]) if "unresolved_ip" in conditional else None)]+=1
    columns=("mcu","identified","adapter","as_supplied_clock","conditional_clock","standard_starter","protected_starter","unmapped_ips","manual_import","unresolved_ips")
    return {"scope":"IOC identity and starter checks only. Controllers inactive. No board, build or user application claims.",
        "cli":sha(EXE),"schema":2,"files":sum(counts.values()),"conditional_hypotheses":OPTIONS,
        "rows":[dict(zip(columns,row),files=count) for row,count in sorted(counts.items())]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("files",type=Path,nargs="+")
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    result=inventory(args.files)
    for v in result["rows"]:
        print(*v.values())
    if args.out:
        with args.out.open("x",encoding="utf8",newline="\n") as out:
            json.dump(result,out,indent=2,sort_keys=True)
            out.write("\n")
