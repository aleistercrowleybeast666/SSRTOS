"""Full-speed peripheral mode import with board power confirmed separately."""
import argparse,tomllib
from pathlib import Path
from arm_fixture import command,need,suite

PORT="""Mcu.IP0=USB_OTG_FS
USB_OTG_FS.VirtualMode=Device_Only
PA11.Signal=USB_OTG_FS_DM
PA12.Signal=USB_OTG_FS_DP
NVIC.OTG_FS_IRQn=true:0:0
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_PLLCLK
RCC.HSE_VALUE=8000000
PH0-OSC_IN.Signal=RCC_OSC_IN
PH1-OSC_OUT.Signal=RCC_OSC_OUT
"""
F4="""RCC.PLLSourceVirtual=RCC_PLLSOURCE_HSE
RCC.APB1CLKDivider=RCC_HCLK_DIV4
RCC.APB2CLKDivider=RCC_HCLK_DIV2
RCC.PLLM=4
RCC.PLLN=168
RCC.PLLP=RCC_PLLP_DIV2
RCC.PLLQ=7
RCC.SYSCLKFreq_VALUE=168000000
"""
H7="""RCC.PLL1Source=RCC_PLLSOURCE_HSE
RCC.PLLM1=1
RCC.PLLN1=100
RCC.PLLP1=2
RCC.PLL3M=1
RCC.PLL3N=24
RCC.PLL3Q=4
RCC.USBClockSelection=RCC_USBCLKSOURCE_PLL3
RCC.AHBCLKDivider=RCC_HCLK_DIV2
RCC.APB1CLKDivider=RCC_HCLK_DIV2
RCC.APB2CLKDivider=RCC_HCLK_DIV2
RCC.D1PPRE=RCC_HCLK_DIV2
RCC.D3PPRE=RCC_HCLK_DIV2
"""
def prepare(root,key):
    h7=key.startswith("h743")
    mcu="STM32H743ZIT6" if h7 else "STM32F407VET6"
    src=root/(key+".ioc")
    src.write_text("Mcu.CPN="+mcu+"\n"+PORT+(H7 if h7 else F4),"utf8")
    board=["--ldo","--usb-power","external"] if h7 else ["--vdd-min-mv","2700"]
    return src,board

def one(path,key):
    path.mkdir()
    src,board=prepare(path,key)
    info=command("assess",src,"--enable","USB",*board)
    need(info["protected"]["starter"]["status"]=="PASS" and info["clock"]["status"]=="derived","import")
    need(info["protected_evidence"]["status"]=="UNKNOWN","no artifact")
    dest=path/"USB sample"
    args=("new",dest,"protected_app","--ioc",src,"--enable","USB","--owner","client",*board)
    view=command(*args,"--preview")
    command(*args,"--review",view["review"])
    hw=tomllib.loads((dest/"hardware.toml").read_text("utf8"))
    d=hw["devices"][0]
    need(d["name"]=="USB" and d["settings"]["init"]==1 and hw["pins"]=={"PA11":"USB_DM","PA12":"USB_DP"},"routes")
    need(key!="h743" or d["settings"]["usb_regulator"]==0,"power")
    again=command("import-ioc",src,dest,*board)
    need(not again["changes"] and not again["conflicts"],(again["changes"],again["conflicts"]))
    command("validate",dest)
    failures=0
    if key=="h743":
        r=command("assess",src,"--enable","USB","--ldo")
        need(r["protected"]["starter"]["status"]!="PASS","unknown H743 supply")
        failures+=1
        again=command("import-ioc",src,dest,"--ldo")
        need(not again["changes"] and not again["conflicts"],"lost USB regulator")
    for text in ("Host","OTG"):
        src.write_text(src.read_text("utf8").replace("Device_Only",text).replace("=Host","="+text),"utf8")
        result=command("assess",src,"--enable","USB",*board)
        for mode in ["standard","protected"]:
            need(result[mode]["starter"]["status"]!="PASS","host interpreted as device")
        failures+=1
    print("PASS",key,hw["cpu_hz"],d["settings"])
    return dict(mcu=hw["mcu"],cpu_hz=hw["cpu_hz"],usb=d,preview="PASS",reimport="PASS",config="PASS",
                artifact="UNKNOWN",hardware="UNKNOWN",rejects=failures)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    suite(["f407","h743"],one,p.parse_args().out)
