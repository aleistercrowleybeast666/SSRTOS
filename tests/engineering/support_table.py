"""Exercise exclusions on real historical rows. No records are modified."""
from pathlib import Path
from copy import deepcopy
import json
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import stm32_support as support


def current_evidence(table, native):
    records = support.extension_records()
    db = table["input_index"]
    check = lambda data: support.extension_summary(db, native, table["stm32_modes"], *data)
    assert check(records) == table["cubemx_review"]
    modes = table["stm32_modes"]
    for key, added in [
        ("protected_board_verified", "STM32G474RCT6"),
        ("protected_capable", modes["classes"]["standard_only"][0]),
        ("unavailable", sorted(native)[0]),
    ]:
        bad = deepcopy(modes)
        bad["classes"][key].append(added)
        bad["classes"][key].sort()
        try:
            support.extension_summary(db, native, bad, *records)
        except ValueError:
            continue
        raise AssertionError(key)
    cases = [
        ((0,"catalog","counts","native"), 0),
        ((0,"catalog","groups","STM32G4","standard_config"), True),
        ((0,"catalog","digest"), ""),
        ((0,"results",0,"mode"), "Protected"),
        ((0,"results",0,"mcu"), sorted(native)[0]),
        ((0,"results",0,"mcu"), records[0]["results"][1]["mcu"]),
        ((0,"results",0,"mode_only_rejected"), False),
        ((0,"results",0,"protected_adapter"), not records[0]["results"][0]["protected_adapter"]),
        ((0,"results",0,"protected_adapter"), 1),
        ((0,"results",0,"ram"), True),
        ((0,"results",0,"elf"), ""),
        ((0,"results",0,"family"), "STM32MP1"),
        ((0,"ioc","status"), "UNKNOWN"),
        ((1,"verifier"), "0"*64),
        ((1,"db","sha256"), "0"*64),
        ((1,"physical"), "PASS"),
        ((1,"test"), "0"*64),
        ((1,"results",0,"header"), ""),
        ((1,"results",0,"controllers"), {"GPIOA":"Native"}),
        ((1,"results",0,"snapshot"), ""),
        ((2,"phase"), "inherited"),
        ((2,"results",0,"profile"), "0"*64),
        ((2,"results",0,"reload"), 31999),
        ((2,"results",1,"reset_hz"), 4000000),
        ((2,"results",1,"verdict"), "FAIL"),
        ((2,"results",2,"startup_ram"), 320*1024),
    ]
    for keys, value in cases:
        data = deepcopy(records)
        item = data
        for key in keys[:-1]:
            item = item[key]
        item[keys[-1]] = value
        try:
            check(data)
        except ValueError:
            continue
        raise AssertionError(keys)
    print("PASS",len(cases),"invalid CubeMX summaries rejected")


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
    current_evidence(table,names)
    assert total>0
    print("PASS",len(names),"parts,",total,"rejected mutations")


if __name__=="__main__":
    main()
