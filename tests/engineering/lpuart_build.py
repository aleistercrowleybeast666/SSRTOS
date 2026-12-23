"""Low-power UART on both MCU families, legacy USART regression and no-plan SPI6."""
import argparse,json
from pathlib import Path
import ioc_start,spi_extra
from arm_fixture import command,device_source,policy,build,need,suite

C="""#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    uint32_t data = 0u;
    if (ss_driver_uart_receive_try(SS_DEVICE_LPUART1,&data) == SS_OK) {
        (void)ss_driver_uart_send_try(SS_DEVICE_LPUART1,data);
    }
}
"""
CLOCK="""RCC.LPUART1ClockSelection=RCC_LPUART1CLKSOURCE_LSE
RCC.LSEState=RCC_LSE_ON
RCC.LSE_VALUE=32768
PC14.Signal=RCC_OSC32_IN
PC15.Signal=RCC_OSC32_OUT
"""
for family,info in {"g474":("G474RE","PC1","PC0"),"h743":("H743ZI","PB6","PB7")}.items():
    mcu,tx,rx=info
    body=f"{tx}.Signal=LPUART1_TX\n{rx}.Signal=LPUART1_RX\nLPUART1.BaudRate=9600\n"
    body+=CLOCK if family=="g474" else "LPUART1.ClockPrescaler=UART_PRESCALER_DIV2\n"
    ioc_start.CASES[family+"_low_p"]=("STM32"+mcu+"T6",body,"USART2,LPUART1",["--ldo"] if family=="h743" else [])

def native(path,key,inputs):
    if key.endswith("_p"):
        return ioc_start.one(path,key,True)
    if key.startswith("H743"):
        return spi_extra.one(path,key)
    family,method=key.split("_")
    g4=family=="g474"
    vendor=method in ("HAL","LL")
    tx,rx=("PA2","PA3") if g4 else ("PB6","PB7")
    extra=", dma_rx=1, dma_tx=1, idle=1, dma_circular=1" if method=="dma" else ", rx_irq=1, idle=1" if method=="irq" else ""
    irqline=("irq=91" if g4 else "irq=142") if method in ("dma","irq") else ""
    hw=device_source(family)+f"""
[pins]
{tx}="LPUART1_TX"
{rx}="LPUART1_RX"
[[devices]]
name="LPUART1"
pins=["{tx}","{rx}"]
{irqline}
settings={{init=1, baud=9600{extra}}}
"""
    rights='"read","write"'+(',"dma"' if method=="dma" else '')
    gr=f'  {{device="LPUART1",rights=[{rights}],exclusive=true}},'
    sys=policy("lp_client","client.c",gr,not vendor).replace("stack_bytes = 16384","stack_bytes = 4096")
    path.mkdir()
    for name,src in {"hardware.toml":hw,"system.toml":sys,"client.c":C}.items():
        (path/name).write_text(src,"utf8")
    command("validate",path)
    if vendor:
        src=inputs[family.upper()]
        args=("vendor",path,"--owner","client","--select","LPUART1="+method,"--transfer",
              "--hal",src["hal"],"--header",src["cmsis"],"--core",src["core"])
        rev=command(*args)
        command(*args,"--apply","--review",rev["review"])
        result=build(path,{})
        dep=json.loads((path/".ss/build/evidence.json").read_bytes())["dependencies"]["client"]
        header="_ll_lpuart.h" if method=="LL" else "_hal_uart.h"
        need(any(i.endswith(header) for i in dep) and any(i.endswith("ss_vendor_bridge.c") for i in dep),header)
        result["pack"]=rev["snapshot"]["sha256"]
        return result
    rejects=0
    for sub,why in [(", oversampling=8","LPUART"),(", prescaler=5","UART"),*(
        [(", dma_tx=1, dma_rx=1","unsupported DMA route LPUART1")] if not g4 else [])]:
        text=hw.replace("9600","9600"+sub)
        if sub==", dma_tx=1, dma_rx=1":
            text=text.replace(extra,"").replace(irqline,"")
            (path/"system.toml").write_text(sys.replace('"read","write"','"read","write","dma"'),"utf8")
        (path/"hardware.toml").write_text(text,"utf8")
        command("validate",path,reject=why)
        rejects+=1
    (path/"system.toml").write_text(sys,"utf8")
    table=("IP_ROUTES",[0,4,8,12,13,14,15],"native instance route mismatch")
    result=build(path,{"hardware.toml":hw},table)
    result["rejects"]=rejects
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--local",type=Path,required=True)
    args=p.parse_args()
    inputs=json.loads(args.local.read_bytes())["parts"]
    suite(["g474_low_p","h743_low_p","g474_dma","h743_irq","h743_LL","g474_HAL","H743ZI_irq_rs","H743VI_step_c"],
          lambda path,key:native(path,key,inputs),args.out,3)
