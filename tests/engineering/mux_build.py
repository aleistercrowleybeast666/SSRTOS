"""Offline peripheral clock routing under non-reset trees. No attached targets."""
import argparse
import re
import tomllib
from pathlib import Path

import can_build
import scan_build
import bus_build
import uart_build
from arm_fixture import build, command, need, suite
from clock_build import preview

PROFILES={
    "f103":dict(source="PLL_HSE",cpu_hz=72000000,hse_hz=8000000,
                peripheral_hz={"USB":48000000,"RTC":40000}),
    "f407":dict(source="PLL_HSI",cpu_hz=168000000,options=dict(vdd_min_mv=2700,lse_hz=32768),
                peripheral_hz={"SDIO":48000000,"RTC":32768}),
    "g474":dict(source="PLL_HSI",cpu_hz=160000000,
                options=dict(outputs={"PLL1Q":8,"PLL1P":10},
                             kernels={"ADC12":"PLL1P","ADC345":"PLL1P"}),
                peripheral_hz={"FDCAN1":40000000,"I2C1":16000000,"I2C2":16000000,
                               "I2C3":16000000,"I2C4":16000000,"USART2":16000000,
                               "USB":48000000,"LPTIM1":32000}),
    "h743":dict(source="PLL_HSE",cpu_hz=400000000,hse_hz=8000000,
                options=dict(confirm_ldo=True,lse_hz=32768,
                    pll2={"m":2,"n":96,"p":12,"q":6,"r":12},
                    pll3={"m":2,"n":60,"p":10,"q":5,"r":15},
                    kernels={"ADC":"PLL2P","SPI123":"PLL2P","SPI45":"PLL2Q","I2C123":"PLL3R",
                             "I2C4":"PLL3R","SDMMC1":"PLL2R","USART2":"HSI","LPTIM1":"LSE"}),
                peripheral_hz={"FDCAN1":40000000,"USB":48000000,"RTC":32768}),
}


def one(path,key):
    board,mode,test=key.split("_")
    raw={"bus":bus_build,"scan":scan_build,"uart":uart_build,"can":can_build}[test].fixture(board,mode=="protected")
    files=raw[0] if isinstance(raw,tuple) else raw
    hw=files["hardware.toml"]
    mcu=tomllib.loads(hw)["mcu"]
    sr=preview(mcu,PROFILES[board],"solve")
    need(sr==preview(mcu,sr["clock"]),"manual preview differs")
    cpu=sr["toml"].splitlines()[0]
    prefix,sep,rest=hw.partition("[")
    files["hardware.toml"]=re.sub(r"(?m)^cpu_hz\s*=.*$",cpu,prefix,count=1)+"\n"+sr["toml"][len(cpu):]+"\n"+sep+rest
    bad=test=="scan" and mode=="standard"
    check=("CLOCK_CHECKS",[4,8,20],"clock table differs") if bad else None
    result=build(path,files,check,record=bad)
    platform=command("platform",path)
    rates=platform["clocks"]
    need(rates["cpu_hz"]==sr["cpu_hz"] and platform["board_evidence"]=="UNKNOWN","clock/boundary")
    if test=="scan":
        need(len(rates["adc"])==len(scan_build.PROFILES[board]),"missing ADC clocks")
    if test=="uart" and board in ("g474","h743"):
        need(rates["peripheral_hz"]["USART2"]=={"g474":16,"h743":64}[board]*1000000,"USART2 clock")
    result.update(cpu_hz=rates["cpu_hz"],peripheral_hz=rates["peripheral_hz"],adc=rates["adc"],
                  selectors=rates["selected"])
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    cases=[f"{k}_standard_{test}" for k in PROFILES for test in ("scan","bus","uart")]
    cases.extend(["h743_protected_bus","f407_protected_scan","g474_protected_can",
                  "h743_protected_can","g474_protected_scan","h743_protected_scan"])
    suite(cases,one,args.out,3)
