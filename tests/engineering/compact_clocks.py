"""Package-specific clock constraints, gate ordering and exclusion tests. Offline only."""
from pathlib import Path
import argparse
import json
import subprocess
import tempfile
from arm_fixture import EXE, ROOT, command, need
from port_baseline import sha


def solve(mcu, source, hz, reject=False, **kwargs):
    request=dict(mcu="STM32"+mcu,clock=dict(source=source,cpu_hz=hz,**kwargs))
    proc=subprocess.run([EXE,"studio","solve","--json"],cwd=ROOT,input=json.dumps(request).encode(),
                        capture_output=True,timeout=25)
    response=json.loads(proc.stdout)
    if reject:
        need(not response["ok"] and bool(proc.returncode) and response["code"]=="SS221", str(response)[:280])
        return response["message"]
    need(response["ok"] and proc.returncode==0,str(response)[:280])
    return response["data"]


def check():
    catalog=command("catalog")
    cases=[]
    denies=[]
    for family,limit,scale in (("F401",84,2),("F411",100,1)):
        part=family+"CCU6"
        target="STM32"+part
        p=next(c for c in catalog["profiles"] if c["mcu"]==target)
        need(p["clock_key"]==family.lower() and not (p["gpio"][1]>>11&1),"incorrect package or clock")
        need([b["name"] for b in catalog["memory"][target]]==["SRAM"],"spurious CCM")
        absent={"USART3","ADC2","ADC3","TIM6","TIM7","TIM8","TIM12","UART5","CAN1","CAN2","DAC","SDIO"}
        available=command("vendor","--mcu",target)["controllers"]
        need(not (absent&available.keys()) and available["TIM11"]["pin_free_timer"],"wrong gate subset")
        for floor in (1800,2700):
            a=solve(part,"PLL_HSI",limit*1000000,options={"vdd_min_mv":floor})
            c,r=a["clock"],a["rates"]
            need(c["voltage_scale"]==scale and r["apb1_hz"]==limit*500000
                 and r["apb2_hz"]==limit*1000000,"invalid power limits")
            need(c["flash_wait_states"]==(limit-1)//(30 if floor>=2700 else 16),"latency")
            seq=a["initialization"]["steps"]
            def op(address,write_mask,value):
                return next(i for i,s in enumerate(seq) if s[:3]==[address,write_mask,value])
            lock=seq.index([0x40023800,0,0,1<<25,1<<25])
            ready=seq.index([0x40007004,0,0,1<<14,1<<14])
            need(op(0x40007000,3<<14,(4-scale)<<14)<op(0x40023800,1<<24,1<<24)
                 <lock<ready<op(0x40023808,3,2),"voltage scaling sequence")
            cases.append(dict(mcu=target,floor_mv=floor,clock=c,checks=a["initialization"]["checks"]))
        denies.append(solve(part,"PLL_HSI",(limit+1)*1000000,True))
        denies.append(solve(part,"PLL_HSE",48000000,True,hse_hz=8000000,peripheral_hz={"SDIO":48000000}))
        denies.append(solve(part,"PLL_HSE",48000000,True,hse_hz=8000000,
                            options={"kernels":{"SDIO":"PLL1Q"},"outputs":{"PLL1Q":4}}))
        with tempfile.TemporaryDirectory(prefix="ss-f4-plan-") as folder:
            project=Path(folder)/"demo"
            command("new",project,"minimal","--mcu",target)
            for adapter in ("cmsis-dap","stlink"):
                plan=command("flash",project,"--adapter",adapter)
                script=plan["command"][-1]
                need(plan["dry_run"] and script.index("device family mismatch")<script.index("Flash density mismatch")<
                     script.index("protection active")<script.index("write_image")<script.index("verify_image"),"flash plan order")
    audio={"vdd_min_mv":2700,"i2s":dict(m=16,n=192,r=5)}
    standalone=solve("F411RCT6","PLL_HSI",96000000,options=audio)
    row=next(v for v in standalone["initialization"]["steps"] if v[0]==0x40023884)
    need(row[1]&63==63 and row[2]&63==16 and standalone["rates"]["domains"]["I2SR"]==38400000,
         "independent PLLI2SM missing")
    external=solve("F411RCT6","PLL_HSE",96000000,hse_hz=8192000,options={"vdd_min_mv":2700},
                   peripheral_hz={"SDIO":48000000})
    need(external["clock"]["pll"]==dict(m=8,n=375,div=4) and external["clock"]["options"]["outputs"]["PLL1Q"]==8,
         "unexpected HSE solution")
    return dict(schema=1,scope="offline register and package checks only",cli=sha(EXE),primary=cases,
                dedicated_i2s_divider=row,hse=external["clock"],rejected=denies)


if __name__=="__main__":
    p=argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    data=check()
    if args.out:
        with args.out.open("x",encoding="utf-8",newline="\n") as file:
            json.dump(data,file,indent=2,sort_keys=True)
            file.write("\n")
    print("PASS compact clock, package, optional vendor gates and dry run profile checks")
