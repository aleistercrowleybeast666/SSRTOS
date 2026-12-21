"""Standard-only vendor integration checks. No vendor redistributions or probe use."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
import subprocess
from editor import ROOT, run

CONFIG = """
[bindings]
sensor_input = "GPIOA"

[[devices]]
name = "GPIOA"
pins = ["PA0"]
settings = {{ init = 0 }}

[vendor]
api = "HAL_LL"
owner = "blink"
devices = ["sensor_input"]
includes = ["cubemx/Core/Inc", "cubemx/Drivers/HAL/Inc", "cubemx/Drivers/CMSIS/Include", "cubemx/Drivers/Device/Include"]
sources = ["cubemx/Drivers/HAL/Src/{family}_hal_gpio.c", "cubemx/Drivers/HAL/Src/{family}_ll_gpio.c"]
"""
FAMILIES = {"f1": ("STM32F103C8T6", "stm32f103xb"), "h7": ("STM32H743ZIT6", "stm32h743xx")}


def put(path, text):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(text, encoding="utf8", newline="\n")


def setup(d, series):
    run("new", d, "--mcu", FAMILIES[series][0])
    hw = d / "hardware.toml"
    text = hw.read_text(encoding="utf8").replace("devices = []\n", "").replace("[pins]\n", '[pins]\nPA0 = "GPIO_Input"\n') + CONFIG.format(family="stm32" + series + "xx")
    put(hw, text)
    put(d / "cubemx/Core/Src/main.c", '#error "reference main must never be compiled"\n')
    return hw, text


def timebase(d):
    shim = (ROOT / "tools/cli/src/vendor_time.c.in").read_text(encoding="utf8")
    for ms in (1, 4, 1000):
        path = d / "time_check.c"
        exe = d / "time_check.exe"
        put(path, shim.replace("@STEP@", str(ms)).replace("@CPU@", "80000000") + """
#include <assert.h>

static uint64_t waited;
static unsigned int calls;
static SsResult result;

SsTick ss_kernel_time_now(void)
{
    return UINT32_MAX;
}

SsResult ss_kernel_time_sleep(SsTick ticks)
{
    assert(ticks && ticks <= SS_CORE_MAX_INTERVAL);
    if (result == SS_OK)
    {
        waited += ticks;
    }
    calls++;
    return result;
}

int main(void)
{
    const uint32_t delays[] = {0u, 1u, 3u, 4u, 5u, 1000u, 0x3fffffffu,
                               0x40000000u, 0x80000000u, UINT32_MAX};
    assert(SystemCoreClock == 80000000u);
    assert(HAL_GetTick() == (uint32_t)(0u - SS_HAL_MS_PER_TICK));
    for (unsigned int i = 0; i < sizeof(delays) / sizeof(delays[0]); i++)
    {
        uint64_t n = delays[i];
        waited = 0;
        calls = 0;
        HAL_Delay(delays[i]);
        uint64_t ticks = (n + SS_HAL_MS_PER_TICK - 1u) / SS_HAL_MS_PER_TICK;
        assert(waited == (n == 0u ? 0u : ticks + 1u));
        assert(calls <= 4u);
    }
    result = SS_CONTEXT;
    calls = 0;
    HAL_Delay(UINT32_MAX);
    assert(calls == 1u);
    return 0;
}
""")
        subprocess.run(["gcc", "-std=c11", "-Wall", "-Werror", "-I", ROOT / "sdk/c/include",
                        path, "-o", exe], check=True, timeout=15)
        subprocess.run([exe], check=True, timeout=3)
    print("PASS HAL_GetTick wrap and HAL_Delay at 1/250/1000 Hz with a host clock stub")


def negative(d):
    hw, raw = setup(d, "f1")
    src = d / "cubemx/Drivers/HAL/Src/stm32f1xx_hal_gpio.c"
    ll = src.with_name("stm32f1xx_ll_gpio.c")
    put(ll, "void HAL_GPIO_EXTI_IRQHandler(unsigned int pin) { (void)pin; }\n")
    for name in ("CMSIS/Include", "HAL/Inc", "Device/Include"):
        (d / "cubemx/Drivers" / name).mkdir(parents=True, exist_ok=True)
    put(d / "cubemx/Core/Inc/test.h", "#define LINE 2\n")
    for before, after in (("blink", "unknown"), ("init = 0", "init = 1"), ("HAL_LL","LL"),
                          ("stm32f1xx_hal_gpio.c", "main.c"), ("stm32f1xx_hal_gpio.c", "stm32f1xx_hal_cortex.c"),
                          ("stm32f1xx_ll_gpio.c", "stm32f1xx_ll_tim.c"), ("Core/Inc","Core/../Src")):
        assert before in raw
        put(hw, raw.replace(before, after))
        run("validate", d, error="SS223")
    put(hw, raw)
    system = d / "system.toml"
    before = system.read_text(encoding="utf8")
    for a, b, error in (('mode = "Standard"', 'mode = "Protected"', "SS223"),
                        ('tick_hz = 1000','tick_hz = 1024',"SS223"),
                        ('"blink.c"', '"cubemx/Core/Src/main.c"', "SS341")):
        put(system, before.replace(a,b))
        run("validate",d,error=error)
    put(system, before)
    run("test", d, error="SS512")
    for symbol in ("SysTick_Handler", "SystemClock_Config", "TIM5_IRQHandler", "EXTI0_IRQHandler", "HAL_IncTick", "HAL_InitTick"):
        put(src, f"void {symbol}(void) {{}}\n")
        err = run("build", d, error="SS513")
        assert symbol in err["message"]
    put(system, before.replace('lto = true', 'lto = false').replace('opt = "s"', 'opt = "0"'))
    put(src, "void SystemInit(void) {}\n")
    assert "SystemInit" in run("build", d, error="SS513")["message"]
    put(system, before)
    put(src, '#include "test.h"\nint Vendor_ReadLine(void) { return LINE; }\n')
    run("build", d)
    run("verify", d)
    put(d / "cubemx/Core/Src/main.c", "#error updated reference only\n")
    run("verify",d)
    put(d / "cubemx/Core/Inc/test.h","#define LINE 3\n")
    run("verify", d, error="SS454")
    print("PASS explicit vendor allowlist, system resources, unused reference and selected header changes")


def cube(d, series, folder):
    part, mcu = FAMILIES[series]
    fam = "stm32" + series + "xx"
    family = fam[:7].upper() + "xx"
    setup(d, series)
    source = folder.resolve() / "Drivers"
    dest = d / "cubemx/Drivers"
    cmsis = source / "CMSIS"
    core = cmsis / "Include"
    if not (core / "core_cm3.h").is_file():
        core = cmsis / "Core/Include"
    shutil.copytree(core, dest / "CMSIS/Include")
    dev = cmsis / "Device/ST" / family / "Include"
    (dest / "Device/Include").mkdir(parents=True)
    for name in (mcu, fam, "system_" + fam):
        shutil.copyfile(dev / (name + ".h"), dest / "Device/Include" / (name + ".h"))
    hal = source / (family + "_HAL_Driver")
    shutil.copytree(hal / "Inc", dest / "HAL/Inc")
    (dest / "HAL/Src").mkdir()
    for name in ("_ll_gpio.c", "_hal_gpio.c"):
        shutil.copyfile(hal / "Src" / (fam + name), dest / "HAL/Src" / (fam + name))
    put(d / "cubemx/Core/Inc" / (fam + "_hal_conf.h"), f"""#ifndef __{fam.upper()}_HAL_CONF_H
#define __{fam.upper()}_HAL_CONF_H
#define HAL_MODULE_ENABLED
#define HAL_GPIO_MODULE_ENABLED
#define USE_RTOS 0U
#define assert_param(expr) ((void)0U)
#include "{fam}_hal_rcc.h"
#include "{fam}_hal_gpio.h"
#endif
""")
    put(d / "blink.c", f"""#include "{fam}_hal.h"
#include "{fam}_ll_gpio.h"

static volatile uint32_t sample;

void Blink_Run(void)
{{
    for (;;)
    {{
        sample = HAL_GetTick();
        sample += (uint32_t)HAL_GPIO_ReadPin(GPIOA, GPIO_PIN_0);
        sample += LL_GPIO_IsInputPinSet(GPIOA, LL_GPIO_PIN_0);
        HAL_Delay(10u);
    }}
}}
""")
    run("build",d)
    verified = run("verify", d)
    out = d / ".ss/build"
    manifest = json.loads((out / "evidence.json").read_bytes())
    ids = manifest["dependencies"]["blink"]
    assert all("project/cubemx/Drivers/HAL/Src/" + fam + suffix in ids for suffix in ("_hal_gpio.c","_ll_gpio.c"))
    assert not any(k.endswith("/main.c") for k in ids)
    commands = json.loads((out / "commands.json").read_bytes())
    assert not any("main.c" in arg for row in commands for arg in row)
    assert sum(any(arg.endswith("gpio.c") for arg in row) for row in commands) == 2
    artifact = verified["elf_sha256"]
    assert artifact == sha256((out / "firmware.elf").read_bytes()).hexdigest()
    print("PASS",part,folder.name,"HAL+LL GPIO compile/link",len(ids),"inputs",artifact,flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    parser = argparse.ArgumentParser()
    for family in FAMILIES:
        parser.add_argument("--"+family, type=Path, help="installed Cube firmware package root")
    args = vars(parser.parse_args())
    with tempfile.TemporaryDirectory(prefix="vendor-") as tmp:
        base = Path(tmp).resolve()
        if not any(args.values()):
            timebase(base)
            negative(base / "test")
        for series, kind in args.items():
            if kind:
                cube(base / ("vendor_" + series), series, kind)
