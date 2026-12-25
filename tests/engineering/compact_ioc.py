"""Anonymous Cube-style input, shared driver controls, offline only."""
from argparse import ArgumentParser
from pathlib import Path
import tomllib
from arm_fixture import build, command, need, suite

M0 = """Mcu.CPN=STM32C071FBP6
Mcu.IP0=CORTEX_M0+
RCC.HSI_VALUE=48000000
RCC.HSISYSCLKDivider=RCC_HSI_DIV1
RCC.HSIKERCLKDivider=RCC_HSIKER_DIV1
RCC.SYSCLKFreq_VALUE=48000000
PA0.Signal=GPIO_Output
PA2.Signal=USART2_TX
PA3.Signal=USART2_RX
PA5.Signal=SPI1_SCK
PA6.Signal=SPI1_MISO
PA7.Signal=SPI1_MOSI
SPI1.Mode=SPI_MODE_MASTER
SPI1.NSS=SPI_NSS_SOFT
SPI1.BaudRatePrescaler=SPI_BAUDRATEPRESCALER_16
PB3.Signal=GPXTI3
PB3.GPIO_ModeDefaultEXTI=GPIO_MODE_IT_RISING_FALLING
"""
REMAP = r"""Mcu.CPN=STM32G071KBT6
RCC.HSI_VALUE=16000000
RCC.SYSCLKFreq_VALUE=16000000
PA9\ [PA11].Signal=USART1_TX
PA10\ [PA12].Signal=USART1_RX
VP_SYS_VS_PINREMAP.Signal=SYS_VS_PINREMAP
VP_SYS_VS_PINREMAP_10_12.Signal=SYS_VS_PINREMAP_10_12
PB8.Signal=I2C1_SCL
PB9.Signal=I2C1_SDA
I2C1.ClockSpeed=100000
PB3.Signal=SPI1_SCK
PB4.Signal=SPI1_MISO
PB5.Signal=SPI1_MOSI
SPI1.Mode=SPI_MODE_MASTER
SPI1.BaudRatePrescaler=SPI_BAUDRATEPRESCALER_4
PB6.Signal=GPXTI6
PB6.GPIO_ModeDefaultEXTI=GPIO_MODE_IT_RISING
PA1.Signal=S_TIM2_CH2
SH.S_TIM2_CH2.0=TIM2_CH2,PWM Generation2 CH2
TIM2.Period=999
TIM2.Prescaler=15
"""
F4 = """Mcu.CPN=STM32F407VET6
PA5.Signal=SPI1_SCK
PA6.Signal=SPI1_MISO
PA7.Signal=SPI1_MOSI
SPI1.Mode=SPI_MODE_MASTER
SPI1.NSS=SPI_NSS_SOFT
"""
CASES = {"c071":(M0,"GPIOA,GPIOB,USART2,SPI1"),"g071":(REMAP,"SPI1,I2C1,USART1,GPIOB,TIM2"),"f407":(F4,"SPI1")}


def one(path,key):
    raw,names=CASES[key]
    source=path.with_suffix(".ioc")
    source.write_text(raw,encoding="utf8")
    controls=["--enable",names]
    if key=="g071":
        controls+=["--endpoints","I2C1=0x3c"]
    before=command("assess",source)
    info=command("assess",source,*controls)
    need(info["standard"]["starter"]["status"]=="PASS",info["standard"])
    need(info["protected"]["starter"]["status"]=="FAIL" and info["physical"]["status"]=="UNKNOWN",info["protected"])
    if key=="f407":
        need(before["protected"]["starter"]["status"]=="PASS","inactive unmanaged select blocked")
        need("external chip select" in info["protected"]["starter"]["reason"],"no lifecycle rejection")
    args=["new",path,"minimal","--ioc",source,*controls,"--owner","blink"]
    review=command(*args,"--preview")
    h=tomllib.loads(review["hardware_toml"])
    need(next(d for d in h["devices"] if d["name"]=="SPI1")["settings"]["no_cs"]==1,"invented chip select")
    if key=="g071":
        need(sorted(h["remap"])==["PA10","PA9"],"lost remap")
    command(*args,"--review",review["review"])
    delta=command("import-ioc",source,path)
    need(delta["has_baseline"] and not delta["changes"] and not delta["conflicts"],delta["changes"])
    report=build(path,{})
    report.update(reimport=True,protected_enabled="rejected",enabled=names.split(","),hz=h["cpu_hz"])
    if key=="g071":
        # A second edit to the same field must never silently replace the saved mapping.
        config=path/"hardware.toml"
        text=config.read_text("utf8")
        start=text.index("remap = [")
        line=text[start:text.index("]",start)+1]
        config.write_text(text.replace(line,'remap = ["PA9"]'),"utf8")
        source.write_text(raw.replace(r"PA9\ [PA11]","PA9"),encoding="utf8")
        delta=command("import-ioc",source,path)
        need(any("remap" in str(s) for s in delta["conflicts"]),"lost manual remap")
        report["remap_collision_rejected"]=True
    return report


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--out",type=Path)
    suite(list(CASES),one,parser.parse_args().out,3)
