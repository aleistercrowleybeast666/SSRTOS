"""Exercise timer activation via the same editor backend as SSStudio."""
import argparse
from pathlib import Path
import ioc_start
from arm_fixture import suite

BASE="""ClockPrescaler=LPTIM_PRESCALER_DIV8
{0}.Period=319
{0}.ClockSource=LPTIM_CLOCKSOURCE_APBCLOCK_LPOSC
{0}.TriggerSource=LPTIM_TRIGSOURCE_SOFTWARE
"""
ioc_start.CASES["g474_lptim"]=("STM32G474RET6","Mcu.IP0=LPTIM1\nRCC.LPTIM1ClockSelection=RCC_LPTIM1CLKSOURCE_LSI\nLPTIM1."+BASE.format("LPTIM1"),"USART2,LPTIM1",[])
ioc_start.CASES["h743_lptim_p"]=("STM32H743ZIT6","Mcu.IP0=LPTIM5\nRCC.LPTIM345ClockSelection=RCC_LPTIM345CLKSOURCE_LSI\nLPTIM5."+BASE.format("LPTIM5"),"USART2,LPTIM5",["--ldo"])
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path)
    opts=ap.parse_args()
    suite(("g474_lptim","h743_lptim_p"),lambda path,key:ioc_start.one(path,key,opts.out is not None),opts.out)
