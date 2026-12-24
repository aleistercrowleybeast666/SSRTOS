"""Build native + Cube HAL + LL from local upstream inputs. No probe or vendor redistribution."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from arm_fixture import ROOT, build, command, need, policy, sha, suite

CONFIGS={"c031":"STM32C031C6T6","c071":"STM32C071RBT6","g071":"STM32G071RBT6",
         "f103":"STM32F103CBT6","f405":"STM32F405RGT6","f407":"STM32F407VET6","g474":"STM32G474CET6","h743":"STM32H743ZGT6","h743b":"STM32H743BIT6"}

APP="""#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_driver.h"

void Client_Run(void)
{
    for (;;)
    {
        uint32_t value = 0u;
        if (ss_driver_gpio_read(SS_DEVICE_GPIOC, 13u, &value) != SS_OK) { return; }
        if (ss_driver_gpio_write(SS_DEVICE_GPIOA, 0u, value) != SS_OK) { return; }
        if (ss_driver_gpio_read(SS_DEVICE_GPIOB, 0u, &value) != SS_OK) { return; }
        (void)ss_driver_uart_send_try(SS_DEVICE_USART1, value);
        (void)ss_driver_uart_receive_try(SS_DEVICE_CONSOLE, &value);
        @BUS@
        if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
    }
}
"""
BUS="""(void)ss_driver_spi_transfer(SS_DEVICE_SPI1, 0u, value, &value);
        (void)ss_driver_spi_transfer_word(SS_DEVICE_SPI1, 0u, value, &value);
        (void)ss_driver_i2c_read(SS_DEVICE_I2C1, 0x52u, 2u, &value);
        (void)ss_driver_i2c_write(SS_DEVICE_I2C1, 0x52u, 2u, value);"""
RUST="""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run(){
    loop{
        if let Ok(state)=HANDLE_GPIOC.pin(13){
            let _=HANDLE_GPIOA.set_pin(0,state);
            let value=HANDLE_GPIOB.pin(0).unwrap_or(false);
            let _=HANDLE_USART1.send_byte(value.into());
            let _=HANDLE_CONSOLE.receive_byte();
        }
        if ss::sleep(1).is_err(){return}
    }
}
"""


def create(path,kind,inputs):
    part=CONFIGS[kind]
    command("new",path,"minimal","--mcu",part)
    path_hw=path/"hardware.toml"
    hw=path_hw.read_text("utf8").split("devices =")[0]
    pins={"PA0":"GPIO_Output","PB0":"GPIO_Input","PC13":"GPIO_Input",
          "PA9":"USART1_TX","PA10":"USART1_RX","PA2":"USART2_TX","PA3":"USART2_RX"}
    spi=kind.startswith("f")
    if spi:
        pins.update(PA4="SPI1_CS",PA5="SPI1_SCK",PA6="SPI1_MISO",PA7="SPI1_MOSI",PB6="I2C1_SCL",PB7="I2C1_SDA")
    hw+="\n[bindings]\nconsole=\"USART2\"\n[pins]\n"+"".join(f'{pad}="{sig}"\n' for pad,sig in pins.items())
    bindings={"GPIOA":"HAL","GPIOB":"LL","USART1":"LL","console":"HAL"}
    if spi:
        bindings.update(SPI1="LL" if kind=="f405" else "HAL",I2C1="HAL")
    for ip in ["GPIOA","GPIOB","GPIOC","USART1","USART2"]+(["SPI1","I2C1"] if spi else []):
        pads=[p for p,s in pins.items() if (s.startswith("GPIO") and ip=="GPIO"+p[1]) or s.startswith(ip+"_")]
        option=", baud=115200" if ip.startswith("USART") else ""
        hw+=f'\n[[devices]]\nname="{ip}"\npins={json.dumps(pads)}\nsettings={{init=1{option}}}\n'
    path_hw.write_text(hw,"utf8")
    gr='    {device="GPIOC",rights=["read"],first=13,last=13,exclusive=true},\n    {device="GPIOA",rights=["write"],first=0,last=0,exclusive=true}'
    name="client.rs" if kind.startswith("h743") else "client.c"
    sysfile=policy("vendor",name,gr,False).replace("stack_bytes = 16384","stack_bytes = 2048")
    if kind=="g474":
        sysfile=sysfile.replace("lto = false","lto = true")
    (path/"system.toml").write_text(sysfile,"utf8")
    app=RUST if name.endswith(".rs") else APP.replace("@BUS@",BUS if spi else "")
    if kind=="h743b":
        # Same HAL/LL API on two GPIO banks absent on the smaller packages.
        def upper(s):
            return s.replace("GPIOA","GPIOK").replace("GPIOB","GPIOJ")
        path_hw.write_text(upper(hw).replace("PA0","PK0").replace("PB0","PJ0"),"utf8")
        (path/"system.toml").write_text(upper(sysfile),"utf8")
        bindings={upper(ip):backend for ip,backend in bindings.items()}
        app=upper(app)
    (path/name).write_text(app,"utf8")
    command("validate",path)
    inputs=inputs["F407" if kind=="f405" else kind[:4].upper()]
    choices=",".join(k+"="+v for k,v in bindings.items())
    cmd=("vendor",path,"--owner","client","--select",choices,"--hal",inputs["hal"],"--header",inputs["cmsis"],"--core",inputs["core"])
    command(*cmd,reject="SS223")
    cmd+=("--transfer",)
    proposal=command(*cmd)
    need(not (path/"drivers/stm32").exists(),"non-passive preview")
    command(*cmd,"--apply","--review","stale",reject="SS617")
    need(not (path/"drivers/stm32").exists(),"stale preview created files")
    command(*cmd,"--apply","--review",proposal["review"])
    info=command("vendor",path)
    need(info["controllers"]["USART2"]["backend"]=="HAL" and
         info["controllers"]["GPIOC"]["backend"]=="Native","wrong binding")
    snap=proposal["snapshot"]
    vendor=path/snap["prefix"]
    need(sha(vendor/"manifest.json")==snap["sha256"],"driver digest mismatch")
    return snap,cmd


def one(path,kind,inputs):
    snap,cmd=create(path,kind,inputs)
    report=build(path,{})
    out=path/".ss/build"
    evidence=json.loads((out/"evidence.json").read_bytes())
    deps=evidence["dependencies"]["client"]
    need(any(k.endswith("ss_vendor_bridge.c") for k in deps) and any("_ll_usart.h" in k for k in deps)
         and any("_hal_gpio.c" in k for k in deps),"missing bridged dependencies")
    v=json.loads((out/"vendor.json").read_bytes())
    need(len(v["managed_polling"])==(6 if kind.startswith("f") else 4),"wrong route count")
    symbols=subprocess.check_output(["arm-none-eabi-nm",out/"firmware.elf"]).decode()
    if kind!="g474":
        for fn in ("gpio_read","gpio_write","uart_send_try","uart_receive_try"):
            need("__wrap_ss_driver_"+fn in symbols,"missing wrapper "+fn)
    if kind.startswith("f"):
        need("HAL_I2C_Mem_Read" in symbols and ("HAL_SPI_TransmitReceive" in symbols)==(kind!="f405"),
             "C transport not retained")
    info=command("assess",path)
    need(info["protected"]["configuration"]=="FAIL" and not info["automatic_fallback"],"Protected downgrade")
    if kind=="f407":
        from vendor_host import check
        check(path.parent/"dispatch",out/"ss_vendor_bridge.c")
        report["mock_dispatch"]="PASS"
        extra=path/"drivers/stm32/earlier/HAL"
        extra.mkdir(parents=True)
        (extra/"unused.h").write_text("#error unselected revision\n","utf8")
        command("verify",path)
        report["unselected_revision_ignored"]=True
        original=(out/"user_0_bridge.d").read_bytes()
        (out/"user_0_bridge.d").write_bytes(b"replaced: other.c\n")
        command("verify",path,reject="SS45")
        (out/"user_0_bridge.d").write_bytes(original)
        command("verify",path)
        report["depfile_change_rejected"]=True
    target=next((path/snap["prefix"]/"HAL").glob("*_ll_usart.h"))
    original=target.read_bytes()
    target.write_bytes(original+b"\n/* local driver edit */\n")
    command("verify",path,reject="SS454")
    proposal=command(*cmd)
    command(*cmd,"--apply","--review",proposal["review"],reject="snapshot modified")
    need(target.read_bytes()!=original,"local change overwritten")
    target.write_bytes(original)
    command("verify",path)
    report.update(snapshot=snap["sha256"],files=snap["file_count"],managed=v["managed_polling"],
                  entrypoints=v["link"],header_change_rejected=True,application="Rust" if kind.startswith("h743") else "C")
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--local",type=Path,required=True)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--part",choices=CONFIGS)
    parser.add_argument("--jobs",type=int,default=2)
    args=parser.parse_args()
    inputs=json.loads(args.local.read_bytes())["parts"]
    suite([args.part] if args.part else list(CONFIGS),lambda path,key:one(path,key,inputs),args.out,args.jobs)
