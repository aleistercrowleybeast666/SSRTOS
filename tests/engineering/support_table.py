"""Exercise exclusions on real historical rows. No records are modified."""
from pathlib import Path
from copy import deepcopy
import json
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import stm32_support as support


def main():
    table=json.loads((ROOT/"docs/stm32-support.json").read_bytes())
    names={r["mcu"] for r in table["parts"]}
    files={name:json.loads((support.LAB/(name+".json")).read_bytes())["results"]
           for name in table["archived_builds"]}
    total=0
    for row in table["parts"]:
        for mode in ("Standard","Protected"):
            ref=row[mode.lower()+"_image"]
            if ref is None:
                continue
            source,key=ref
            raw=files[source][key]
            assert raw["mode"]==mode and raw["mcu"]==row["mcu"] and support.valid(raw)
            bad=[("flash",True),("ram",0),("mcu",None),("artifact","FAIL"),
                 ("hardware","PASS"),("elf","00"),("binary",""),("inputs",{})]
            if mode=="Protected":
                bad+=[("theorem_count",True),("theorem_count",0),("theorem_count",None)]
            for name,value in bad:
                copy=deepcopy(raw)
                copy[name]=value
                assert not support.valid(copy),(ref,name)
                total+=1
    assert all(lab["board"] in names and lab["build"] in names for lab in support.hardware())
    assert total>0
    print("PASS",len(names),"parts,",total,"rejected mutations")


if __name__=="__main__":
    main()
