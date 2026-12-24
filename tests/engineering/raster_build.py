"""H743 DMA2D service. Cross-compile, inspect the AXI allocation, reject invalid grants."""
import argparse
import json
from pathlib import Path

from arm_fixture import build, command, device_source, need, policy, suite

C = """#include "ss_config.h"
#include "ss_driver.h"
_Static_assert(sizeof(SsDma2dRequest) == 68, "DMA2D descriptor");

void Client_Run(void)
{
    SsDma2dRequest paint = { .width = 320, .height = 240, .color = 0x07e0 };
    const SsId id = SS_DEVICE_DMA2D;
    SsDriverPacket data;
    if (ss_driver_dma2d_start(id, SS_DMA2D_FILL, &paint, 20) == SS_OK &&
        ss_driver_bus_poll_try(id, paint.generation, &data) == SS_WOULD_BLOCK)
    {
        (void)ss_driver_bus_cancel(id, paint.generation);
    }
}
"""
RUST = """#![no_std]

use ss::driver::{Device, Dma2dCommand, Dma2dRequest};

#[no_mangle]
pub extern "C" fn Client_Run() {
    let d=Device(0);
    let paint=Dma2dRequest {width:320,height:240,color:0xf800,..Default::default()};
    if let Ok(ticket)=d.dma2d_start(Dma2dCommand::Fill,paint,20) {
        if d.bus_poll_try(ticket).is_err() {
            let _=d.bus_cancel(ticket);
        }
    }
}
"""
GRANT = '  {device="DMA2D",first=0,last=0,rights=["read","write","dma"],exclusive=true}'


def fixture(key):
    hw = device_source("h743")
    if "_cold" in key:
        hw = hw.replace("dcache = true", "dcache = false")
    hw += """
[[devices]]
name="DMA2D"
settings={init=1,width=320,height=240}
"""
    source = "client.rs" if key.endswith("_rs") else "client.c"
    sys = policy(key, source, GRANT, key.startswith("protected"))
    return {"hardware.toml": hw, "system.toml": sys, source: C if source == "client.c" else RUST}


def reject(path, files):
    path.mkdir()
    for k, v in files.items():
        (path/k).write_text(v, "utf8")
    scenarios = [
        ("hardware", "width=320", "width=0", "DMA2D"),
        ("hardware", "width=320", "width=2048", "DMA2D"),
        ("hardware", "width=320", "width=640", "DMA2D"),
        ("hardware", "width=320,height=240", "width=17,height=15", "DMA2D"),
        ("hardware", "settings=", "irq=90\nsettings=", "DMA2D"),
        ("hardware", "width=320", "width=320,dma_tx=1", "DMA2D"),
        ("system", "exclusive=true", "exclusive=false", "exclusive"),
        ("system", "last=0", "last=1", "DMA2D"),
        ("system", ',"dma"', '', "DMA2D"),
        ("system", GRANT, "", "DMA2D"),
    ]
    for name, old, new, reason in scenarios:
        k = name + ".toml"
        need(old in files[k], old)
        (path/k).write_text(files[k].replace(old, new), "utf8")
        command("validate", path, reject=reason)
        (path/k).write_text(files[k], "utf8")
    return len(scenarios)


def one(path, key):
    files = fixture(key)
    test = key == "protected_c"
    count = reject(path, files) if test else 0
    mutations = ("DEVICES", (4, 6, 8, 12), "device table mismatch") if test else None
    report = build(path, files, mutations, record=test)
    shape = json.loads((path/".ss/build/image.json").read_bytes())["raster"]
    need(shape["bytes"] == 320*240*2 and shape["coherency_required"] == ("_cold" not in key)
         and shape["address"] % 32 == 0 and 0x24000000 <= shape["address"] <= 0x24080000-shape["bytes"]
         and shape["hardware"] == "UNKNOWN", shape)
    report.update(surface=shape, invalid_configs=count)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path)
    p.add_argument("--jobs", type=int, default=2)
    args = p.parse_args()
    suite(["protected_c", "standard_rs", "standard_cold_c", "protected_cold_rs"], one, args.out, args.jobs)
