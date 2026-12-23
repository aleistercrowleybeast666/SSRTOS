"""Preview all installed RCC multiplexer encodings using Cube HAL spellings."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import tempfile
import tomllib

from arm_fixture import EXE,command,device_source,need
from clock_fields import ROOT,sha,symbol

TABLE=ROOT/"platform/stm32/selectors.toml"
PARAMS={
    "g474":dict(PLLM="RCC_PLLM_DIV4",PLLN=48,PLLR="RCC_PLLR_DIV2",PLLP=8,PLLQ=4),
    "f407":dict(PLLM=8,PLLN=144,PLLP=2,APB1CLKDivider=4,APB2CLKDivider=2,PLLI2SN=192,PLLI2SR=4),
    "h743":dict(PLLM1=8,PLLN1=36,PLLP1=2,PLLQ1=6,AHBCLKDivider=2,APB1CLKDivider=2,APB2CLKDivider=2)
}


def example(board,group,src):
    part=tomllib.loads(device_source(board))["mcu"]
    fields=dict(SYSCLKSource="RCC_SYSCLKSOURCE_PLLCLK",PLLSourceVirtual="RCC_PLLSOURCE_HSI")
    if board=="f103":
        fields.update(PLLMUL="RCC_PLL_MUL12",APB1CLKDivider=2)
        if src=="PLL1_1P5":
            fields.update(PLLMUL="RCC_PLL_MUL9",HSE_VALUE=8000000,HSEState="RCC_HSE_ON",
                          SYSCLKFreq_VALUE=72000000,PLLSourceVirtual="RCC_PLLSOURCE_HSE")
    else:
        fields.update(PARAMS[board])
    if src.startswith(("PLL2","PLL3")):
        fields.update({src[:4]+k:v for k,v in [("M",8),("N",48),(src[-1],8)]})
    if src=="LSE":
        fields.update(LSE_VALUE=32768,LSEState="RCC_LSE_ON")
    if src=="HSE":
        fields.update(HSE_VALUE=8000000,HSEState="RCC_HSE_ON")
    label="QSPI" if group=="QUADSPI" else group
    fields[label+"ClockSelection"]=symbol(board,group,src)
    return f"Mcu.CPN={part}\n"+"".join(f"RCC.{key}={v}\n" for key,v in fields.items())


def test(directory,key):
    board,group,src=key
    file=directory/("-".join(key)+".ioc")
    file.write_text(example(*key),"utf8")
    result=command("import-ioc",file)
    reason=result["conflicts"] or result["clock_review"]["message"]
    need(result["clock_review"]["status"]=="derived" and result["can_apply"] and
         result["clock_applied_to_proposal"], (key,reason))
    plan=result["hardware"]["clock"]
    need(plan["options"]["kernels"].get(group)==src,(key,plan))
    need(not result["unknown"],(key,result["unknown"]))
    return sha(file)


def run():
    table=tomllib.loads(TABLE.read_text("utf8"))
    tasks=[(part,name,v) for part,mux in table.items() for name,d in mux.items() for v in d["sources"] if v]
    with tempfile.TemporaryDirectory(prefix="ss IO 时钟 ") as temp,ThreadPoolExecutor(max_workers=3) as pool:
        hashes=list(pool.map(lambda k:test(Path(temp),k),tasks))
    print("PASS",len(tasks),"clock encodings from",sum(map(len,table.values())),"selectors")
    return dict(schema=1,table=sha(TABLE),cli=sha(EXE),generator=sha(__file__),
                status="PASS",scope="synthetic IOC preview only, board UNKNOWN",
                inputs={".".join(k):h for k,h in zip(tasks,hashes)})


if __name__=="__main__":
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out",type=Path)
    path=args.parse_args().out
    result=run()
    if path:
        with path.open("x",encoding="utf8",newline="\n") as f:
            json.dump(result,f,sort_keys=True,indent=2)
            f.write("\n")
