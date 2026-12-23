"""Native port and activation from IOC fixtures. Never runs the resulting firmware."""
import argparse
import json
from pathlib import Path
import tempfile
from arm_fixture import ROOT, command, build, suite, need

UART="""PA2.Signal=USART2_TX
PA3.Signal=USART2_RX
USART2.BaudRate=57600
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI
"""
DMA="""Dma.Request0=USART2_RX
Dma.Request1=USART2_TX
Dma.USART2_RX.0.Instance=DMA1_Stream5
Dma.USART2_RX.0.Mode=DMA_CIRCULAR
Dma.USART2_TX.1.Instance=DMA1_Stream6
Dma.USART2_TX.1.Channel=DMA_CHANNEL_4
"""
BUS="""PB6.Signal=I2C1_SCL
PB7.Signal=I2C1_SDA
I2C1.ClockSpeed=100000
PC13.Signal=GPIO_Input
PA0.Signal=GPIO_Output
"""
ADC="""PC0.Signal=ADCx_IN10
PA1.Signal=ADC12_IN1
ADC1.Channel-0#ChannelRegularConversion=ADC_CHANNEL_10
ADC1.Rank-0#ChannelRegularConversion=1
ADC1.Channel-1#ChannelRegularConversion=ADC_CHANNEL_1
ADC1.Rank-1#ChannelRegularConversion=2
ADC1.NbrOfConversion=2
ADC1.ClockPrescaler=ADC_CLOCK_SYNC_PCLK_DIV4
"""
PWM="""PB6.Signal=S_TIM4_CH1
SH.S_TIM4_CH1.0=TIM4_CH1,PWM Generation1 CH1
TIM4.Period=999
TIM4.Prescaler=15
"""
SPI="""PB13.Signal=SPI2_SCK
PB14.Signal=SPI2_MISO
PB15.Signal=SPI2_MOSI
PB12.Signal=SPI2_NSS
SPI2.NSS=SPI_NSS_HARD_OUTPUT
SPI2.Mode=SPI_MODE_MASTER
SPI2.Direction=SPI_DIRECTION_2LINES
SPI2.DataSize=SPI_DATASIZE_8BIT
"""
DEBUG=r"""PA13\ (JTMS/SWDIO).Signal=DEBUG_JTMS-SWDIO
PA14\ (JTCK/SWCLK).Signal=DEBUG_JTCK-SWCLK
RCC.APB1Freq_Value=64000000
RCC.APB3Freq_Value=64000000
RCC.APB4Freq_Value=64000000
"""
CASES={
 "f103_bus":("STM32F103CBT6",BUS,"USART2,I2C1,GPIOA,GPIOC",["--endpoints","I2C1=0x3c"]),
 "f405_pwm":("STM32F405RGT6",PWM,"USART2,TIM4",[]),
 "f407_dma_p":("STM32F407VET6",DMA,"USART2",[]),
 "f407_scan_p":("STM32F407VGT6",ADC,"USART2,ADC1",[]),
 "g474_spi_p":("STM32G474RET6",SPI,"USART2,SPI2",[]),
 "h743_bus_p":("STM32H743ZGT6",DEBUG+BUS,"USART2,I2C1,GPIOA,GPIOC",["--ldo","--endpoints","I2C1=0x3c"]),
 "h743_basic":("STM32H743ZIT6",DEBUG,"USART2",["--ldo"]),
}


def negative(path,ioc,raw):
    args=("new",path,"minimal","--ioc",ioc)
    command(*args,"--enable","USART2","--owner","absent",reject="SS622")
    command(*args,"--enable","USART2,USART2",reject="SS003")
    command(*args,"--enable","USART2","--endpoints","I2C1=3",reject="SS622")
    command(*args,"--enable","I2C1",reject="SS622")
    command(*args,"--enable","I2C1","--endpoints","I2C1=0x78",reject="I2C")
    command(*args,"--enable","I2C1","--endpoints","I2C1=0x33,I2C1=0x33",reject="SS622")
    command(*args,"--enable","TIM5",reject="SS614")
    command("new",path,"protected_app","--ioc",ioc,reject="SS015")
    command(*args,"--mcu","STM32F407VET6",reject="SS613")
    inactive=command(*args,"--preview")
    need(not inactive["ioc"]["active"] and not inactive["ioc"]["grants"]["blink"],"implicit ownership")
    ioc.write_text(raw+"# changed\n","utf8")
    command(*args,"--review",inactive["review"],reject="SS617")
    ioc.write_text(raw,"utf8")
    need(not path.exists(),"rejected proposal left files")
    return 10


def one(path,key,compile_image):
    mcu,body,enable,board=CASES[key]
    template="protected_app" if key.endswith("_p") else "minimal"
    mode="protected" if key.endswith("_p") else "standard"
    owner="client" if key.endswith("_p") else "blink"
    path=path/"移植 工作区"/"示例 1"
    source=path.parents[1]/"参考 工程.ioc"
    source.parent.mkdir(parents=True)
    raw="Mcu.CPN="+mcu+"\n"+UART+body
    source.write_text(raw,"utf8")
    rejects=negative(path,source,raw) if key=="f103_bus" else 0
    controls=("--enable",enable,*board)
    info=command("assess",source,*controls)
    starter=info[mode]["starter"]
    need(starter["status"]=="PASS" and info[mode]["configuration"]=="UNKNOWN"
         and info["protected_evidence"]["status"]=="UNKNOWN", (key,starter))
    if key=="f103_bus":
        need(info["protected"]["starter"]["status"]=="FAIL","unsupported port")
    if DEBUG in body:
        cmd=command("assess",source,"--enable",enable)
        need(cmd["clock"]["status"]=="unsupported" and cmd[mode]["starter"]["status"]=="FAIL","unconfirmed LDO")
    args=("new",path,template,"--ioc",source,"--owner",owner,*controls)
    result=command(*args,"--preview")
    need(not path.exists() and result["ioc"]["grants"]==starter["grants"],"non-passive preview or grant drift")
    commands=result["ioc"]["grants"][owner]
    need({g["device"] for g in commands}==set(enable.split(",")) and all(g["exclusive"] for g in commands),"unexpected grants")
    if BUS in body:
        need(any(g["device"]=="I2C1" and g["first"]==g["last"]==60 for g in commands),"wide I2C range")
    applied=command(*args,"--review",result["review"])
    need(applied["created"] and applied["review"]==result["review"],"wrong apply")
    for name in ("hardware","system"):
        need((path/(name+".toml")).read_text("utf8")==result[name+"_toml"].replace("\r\n","\n"),"draft mismatch")
    copy=path/"cubemx/board.ioc"
    need(copy.read_bytes()==source.read_bytes(),"reference differs")
    command(*args,reject="SS012")
    options=[b for b in board if b=="--ldo"]
    check=command("import-ioc",copy,path,*options)
    need(check["has_baseline"] and not check["conflicts"] and not check["changes"], (key,check["changes"],check["conflicts"]))
    changed=command("assess",path)
    need(changed[mode]["configuration"]=="PASS" and changed["artifact"]["status"]=="UNKNOWN","pre-build status")
    report=build(path,{}) if compile_image else {}
    report.update(starter=template,grants=commands,config="PASS",reimport="PASS",rejections=rejects+1)
    print("PASS",key,len(commands),"grants")
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--dry",action="store_true")
    parser.add_argument("--part",choices=CASES)
    args=parser.parse_args()
    need(not args.dry or not args.out,"no evidence for dry checks")
    suite([args.part] if args.part else list(CASES),lambda p,k:one(p,k,not args.dry),args.out,args.jobs)
