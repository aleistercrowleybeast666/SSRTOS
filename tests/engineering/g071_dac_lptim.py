"""Offline ARM Cortex-M0+ cross-build, ELF verification, tamper, and IOC checks
for native STM32G071 DAC1 + LPTIM1 + LPTIM2 routes. No physical board checks."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from arm_fixture import EXE, build, command, need, suite, tamper
from clock_build import preview

C_CLIENT = """#include "ss_config.h"
#include "ss_driver.h"
#include "ss_comm.h"

void Client_Run(void)
{
    SsLptimSample sample;
    uint32_t events = 0u;
    if (ss_driver_dac_write(SS_DEVICE_DAC1, 1u, 1024u) != SS_OK) { return; }
    if (ss_driver_dac_write_pair(SS_DEVICE_DAC1, 512u, 3072u) != SS_OK) { return; }
    if (ss_driver_lptim_sample(SS_DEVICE_LPTIM1, &sample) != SS_OK) { return; }
    if (ss_driver_lptim_start(SS_DEVICE_LPTIM1, 0u, SS_LPTIM_NOTIFY, 200u) != SS_OK) { return; }
    (void)ss_comm_notify_wait(150u);
    (void)ss_comm_notify_take_try();
    if (ss_driver_lptim_take(SS_DEVICE_LPTIM1, &events) != SS_OK) {
        (void)ss_driver_lptim_cancel(SS_DEVICE_LPTIM1);
    }
    if (ss_driver_lptim_sample(SS_DEVICE_LPTIM2, &sample) != SS_OK) { return; }
    if (ss_driver_lptim_start(SS_DEVICE_LPTIM2, 500u, SS_LPTIM_PERIODIC, 300u) == SS_OK) {
        (void)ss_driver_lptim_cancel(SS_DEVICE_LPTIM2);
    }
}
"""

RS_CLIENT = """#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn Client_Run() {
    if HANDLE_DAC1.dac(1, 256).is_ok() {
        let _ = HANDLE_DAC1.dac_pair(128, 2048);
    }
    if let Ok(cfg) = HANDLE_LPTIM2.lptim_sample() {
        if HANDLE_LPTIM2
            .lptim_start(cfg.default_counts, ss::driver::LPTIM_PERIODIC, 250)
            .is_ok()
        {
            let _ = HANDLE_LPTIM2.lptim_take();
            let _ = HANDLE_LPTIM2.lptim_cancel();
        }
    }
}
"""

G071_IOC = """Mcu.CPN=STM32G071RBT6
Mcu.IP0=DAC1
Mcu.IP1=LPTIM1
Mcu.IP2=LPTIM2
PA4.Signal=DAC1_OUT1
PA5.Signal=DAC1_OUT2
DAC1.DAC_OutputBuffer2=DAC_OUTPUTBUFFER_DISABLE
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI
RCC.HSI_VALUE=16000000
RCC.SYSCLKFreq_VALUE=16000000
RCC.LPTIM1ClockSelection=RCC_LPTIM1CLKSOURCE_LSI
RCC.LPTIM2ClockSelection=RCC_LPTIM2CLKSOURCE_PCLK
LPTIM1.ClockPrescaler=LPTIM_PRESCALER_DIV8
LPTIM1.Period=319
LPTIM1.ClockSource=LPTIM_CLOCKSOURCE_APBCLOCK_LPOSC
LPTIM2.ClockPrescaler=LPTIM_PRESCALER_DIV16
LPTIM2.Period=999
LPTIM2.ClockSource=LPTIM_CLOCKSOURCE_APBCLOCK_LPOSC
NVIC.TIM6_DAC_LPTIM1_IRQn=true:0:0
NVIC.TIM7_LPTIM2_IRQn=true:0:0
"""


def g071_c_fixture():
    plan = preview(
        "STM32G071RBT6",
        dict(
            source="PLL_HSI",
            cpu_hz=64_000_000,
            options=dict(kernels={"LPTIM1": "LSI", "LPTIM2": "PCLK1"}),
        ),
        "solve",
    )
    hardware = (
        """version = 1
board = "g071_dac_lptim_bench"
mcu = "STM32G071RBT6"
package = "LQFP64"
flash_bytes = 131072
ram_bytes = 36864
"""
        + plan["toml"]
        + """
[sleep_clocks]
gate_unused = true

[pins]
PA4 = "DAC1_OUT1"
PA5 = "DAC1_OUT2"

[[devices]]
name = "DAC1"
pins = ["PA4", "PA5"]
settings = { init = 1, unbuffered_mask = 2, initial1 = 100, initial2 = 2048, reset_on_stop = 1 }

[[devices]]
name = "LPTIM1"
irq = 17
settings = { init = 1, prescaler = 8, counts = 320 }

[[devices]]
name = "LPTIM2"
irq = 18
settings = { init = 1, prescaler = 16, counts = 1000 }
"""
    )
    system = """version = 1
name = "g071_dac_lptim_c"
mode = "Standard"

[kernel]
tick_hz = 1000
enforce_permissions = true

[build]
opt = "s"
lto = false
lean = false
impact = false

[[apps]]
name = "client"
sources = ["client.c"]
threads = [{ entry = "Client_Run", priority = 2, stack_bytes = 2048, notify = true }]
permissions = [
  { device = "DAC1", rights = ["write"], first = 1, last = 2, exclusive = true },
  { device = "LPTIM1", rights = ["read", "write"], first = 0, last = 0, exclusive = true },
  { device = "LPTIM2", rights = ["read", "write"], first = 0, last = 0, exclusive = true },
]
"""
    return {"hardware.toml": hardware, "system.toml": system, "client.c": C_CLIENT}


def g071_rs_fixture():
    hardware = """version = 1
board = "g071_lqfp32_bench"
mcu = "STM32G071KBT6"
package = "LQFP32"
cpu_hz = 16000000
flash_bytes = 131072
ram_bytes = 36864

[pins]
PA5 = "DAC1_OUT2"

[[devices]]
name = "DAC1"
pins = ["PA5"]
settings = { init = 1, internal_mask = 1 }

[[devices]]
name = "LPTIM2"
irq = 18
settings = { init = 1, prescaler = 4, counts = 500 }
"""
    system = """version = 1
name = "g071_dac_lptim_rs"
mode = "Standard"

[kernel]
tick_hz = 1000
enforce_permissions = true

[build]
opt = "s"
lto = false
lean = false
impact = false

[[apps]]
name = "client"
sources = ["client.rs"]
threads = [{ entry = "Client_Run", priority = 2, stack_bytes = 2048 }]
permissions = [
  { device = "DAC1", rights = ["write"], first = 1, last = 2, exclusive = true },
  { device = "LPTIM2", rights = ["read", "write"], first = 0, last = 0, exclusive = true },
]
"""
    return {"hardware.toml": hardware, "system.toml": system, "client.rs": RS_CLIENT}


def negatives(path, files):
    path.mkdir(exist_ok=True)
    for k, v in files.items():
        (path / k).write_text(v, "utf8", newline="\n")
    h, s = "hardware.toml", "system.toml"
    cases = [
        (h, "initial1 = 100", "initial1 = 4096", "12-bit"),
        (h, "irq = 17", "irq = 18", "IRQ"),
        (h, "prescaler = 16", "prescaler = 3", "power-of-two"),
        (h, "counts = 320", "counts = 1", "counts"),
        (
            h,
            'name = "LPTIM2"',
            'name = "TIM6"\nirq = 17\nsettings = { init = 1, period_us = 100 }\n\n[[devices]]\nname = "LPTIM2"',
            "conflicting IRQ",
        ),
        (
            s,
            'device = "DAC1", rights = ["write"], first = 1, last = 2, exclusive = true',
            'device = "DAC1", rights = ["write"], first = 1, last = 2, exclusive = false',
            "exclusive",
        ),
        (
            s,
            'device = "LPTIM1", rights = ["read", "write"]',
            'device = "LPTIM1", rights = ["write"]',
            "exclusive",
        ),
        (s, 'mode = "Standard"', 'mode = "Protected"', "SS407"),
    ]
    for name, before, after, reason in cases:
        need(before in files[name], (name, before))
        (path / name).write_text(files[name].replace(before, after, 1), "utf8", newline="\n")
        command("validate", path, reject=reason)
        (path / name).write_text(files[name], "utf8", newline="\n")
    return len(cases)


def ioc_flow(path):
    path.mkdir(exist_ok=True)
    ioc = path / "g071_demo.ioc"
    ioc.write_text(G071_IOC, "utf8", newline="\n")
    assessed = command("assess", ioc)
    act = assessed["activation"]
    need(act["mapped"] == 3, act)
    for dev in ("DAC1", "LPTIM1", "LPTIM2"):
        need(act["devices"][dev]["standard"]["status"] == "PASS", (dev, act["devices"][dev]))
    need(act["mapped_together"]["standard"]["status"] == "PASS", act["mapped_together"])

    proj = path / "g071_proj"
    command(
        "new",
        proj,
        "minimal",
        "--ioc",
        ioc,
        "--enable",
        "DAC1,LPTIM1,LPTIM2",
        "--owner",
        "blink",
        "--shared-sdk",
    )
    built = command("build", proj)
    ver = command("verify", proj)
    need(ver["image"] == "IMAGE_CONSISTENT", ver)
    routes = json.loads((proj / ".ss/build/devices.json").read_bytes())
    by_name = {d["route"]["name"]: d["route"] for d in routes if d.get("route")}
    need(set(by_name) == {"DAC1", "LPTIM1", "LPTIM2"}, by_name)
    need(by_name["LPTIM1"]["words"][0] == 32000 and by_name["LPTIM1"]["words"][2] == 0x4002104C, by_name["LPTIM1"])
    need(by_name["LPTIM2"]["words"][0] == 16000000 and by_name["LPTIM2"]["words"][2] == 0x4002104C, by_name["LPTIM2"])
    print(
        "PASS g071_ioc_e2e STM32G071RBT6",
        built["mode"],
        built["flash_programmed"],
        built["ram_reserved"],
        flush=True,
    )
    return dict(
        mcu="STM32G071RBT6",
        mode=built["mode"],
        flash=built["flash_programmed"],
        ram=built["ram_reserved"],
        artifact="PASS",
        hardware="UNKNOWN",
    )


def one(path, key):
    if key == "g071_ioc_e2e":
        return ioc_flow(path)
    files = g071_c_fixture() if key == "g071_c_dac_lptim" else g071_rs_fixture()
    first = key == "g071_c_dac_lptim"
    neg = negatives(path, files) if first else 0
    table = ("LP_VECTORS", range(6), "LPTIM wake vector") if first else None
    report = build(path, files, table, record=first)
    routes = json.loads((path / ".ss/build/devices.json").read_bytes())
    by_name = {d["route"]["name"]: d["route"] for d in routes if d.get("route")}
    need(by_name["DAC1"]["ip"] == "DacH7" and by_name["DAC1"]["words"][3] == 0, by_name["DAC1"])
    if first:
        need(
            by_name["LPTIM1"]["words"][0] == 32000
            and by_name["LPTIM1"]["words"][2] == 0x4002104C
            and by_name["LPTIM2"]["words"][0] == 64000000
            and by_name["LPTIM2"]["words"][2] == 0x4002104C,
            by_name,
        )
        more = tamper(
            path,
            "IP_ROUTES",
            [0, 16, 40, 64, 80, 104],
            {
                0: ("native instance route mismatch",),
                16: ("native instance parameters mismatch",),
                40: ("native instance route mismatch",),
                64: ("native instance parameters mismatch",),
                80: ("native instance route mismatch",),
                104: ("native instance parameters mismatch",),
            },
        )
        report["route_mutations"] = more
    else:
        need(
            by_name["DAC1"]["words"][1] == 3
            and by_name["LPTIM2"]["words"][2] == 0x4002104C,
            by_name,
        )
    report["negative"] = neg
    return report


CASES = ("g071_c_dac_lptim", "g071_rs_dac_lptim_small", "g071_ioc_e2e")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    suite(CASES, one, args.out, jobs=2)
