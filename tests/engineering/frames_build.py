"""Replay optional long frames in real ARM images, with no serial traffic or hardware access."""
import argparse
import json
from pathlib import Path
import subprocess
import tomllib

from arm_fixture import ROOT, build, command, need, policy, suite
from bdma_build import IOC, reject_image
from burst_build import fixture
from event_build import CHIPS

C = """#include "ss_config.h"
#include "ss_driver.h"

void Client_Run(void)
{
    SsBusFrameRequest request = {.tx_length=128u, .rx_length=128u};
    SsBusFrameWrite part = {.length=64u, .data={0u}};
    SsBusFrameReply result;
    const SsId id = SS_DEVICE_SPI1;
    if (ss_driver_bus_frame_start(id, 0u, &request, 200u) != SS_OK)
    {
        return;
    }
    for (part.offset = 0u; part.offset < request.tx_length; part.offset += part.length)
    {
        if (ss_driver_bus_frame_write(id, request.generation, &part) != SS_OK)
        {
            (void)ss_driver_bus_cancel(id, request.generation);
            return;
        }
    }
    if (ss_driver_bus_frame_read_try(id, request.generation, &result) != SS_OK ||
        result.offset + result.length < result.total)
    {
        (void)ss_driver_bus_cancel(id, request.generation);
    }
}
"""
RS = """#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Client_Run() {
    let device = HANDLE_I2C1;
    if let Ok(token) = device.bus_frame_start(0x52, 256, 256, 500) {
        for i in 0..4 {
            if device.bus_frame_write(token, 64*i, &[0;64]).is_err() {
                let _ = device.bus_cancel(token);
                return;
            }
        }
        if let Ok(part) = device.bus_frame_read_try(token) {
            if part.offset == 0 && part.total == 256 && !part.bytes().is_empty() && part.is_last() {
                return;
            }
        }
        let _ = device.bus_cancel(token);
    }
}
"""
CASES = ["uart_frames", "disabled", "f103_dma", "f407_dma", "g474_dma", "h743_dma",
         "f407_events", "g474_poll", "h743_bdma", "h743_mixed"]
HW, SYS = "hardware.toml", "system.toml"


def inputs(path, key):
    # Return project plus expected capacity, main SRAM directions, D3
    # directions and number of legacy D3 DMA slots (64 bytes each).
    if key == "uart_frames":
        example = ROOT / "examples/uart_frames"
        return {p.name:p.read_text("utf8") for p in example.iterdir()
                if p.suffix in (".toml", ".c")}, 512, 1, 0, 0
    if key == "disabled":
        return fixture("f407", False), 0, 0, 0, 0
    board, transport = key.split("_")
    if transport in ("mixed", "bdma"):
        mixed = transport == "mixed"
        flags = ["--ldo","--enable","USART2,SPI6,I2C4,LPUART1","--endpoints","I2C4=0x52"] if mixed else [
            "--ldo","--enable","SPI6"]
        preview = command("new",path,"minimal","--ioc",IOC,*flags,"--preview")
        hw = preview["hardware_toml"].replace("dcache = false","dcache = true").replace("icache = false","icache = true")
        hw = hw.replace("init = 1","init = 1\nframe_bytes = 4096")
        grants = preview["system_toml"].rsplit("permissions = [",1)[1].split("}]",1)[0]+"}"
        source, body = ("app.rs", RS.replace("I2C1","I2C4")) if mixed else ("app.c", C.replace("SPI1","SPI6"))
        return {source:body, HW:hw, SYS:policy("frames",source,grants,mixed)}, 4096, 2*int(mixed), 5 if mixed else 2, 6 if mixed else 2
    protected = key in ("f407_dma","g474_dma","h743_dma")
    files = fixture(board, protected)
    rust = "stream.rs" in files
    files["stream.rs" if rust else "stream.c"] = RS if rust else C
    n = 4096 if board=="h743" else 511
    hw = files[HW].replace("init=1,",f"init=1,frame_bytes={n},")
    if transport in ("events","poll"):
        hw = hw.replace("dma_tx=1,dma_rx=1,", "").replace(",dma_tx_slot=7","").replace("dma_rx_slot=11,","")
        files[SYS] = files[SYS].replace(',"dma"','')
        if transport=="events":
            hw = hw.replace("init=1,", "init=1,event_irq=1,")
            for dev in tomllib.loads(hw)["devices"]:
                name = dev["name"]
                irq = CHIPS[board]["instances"][name][-1]
                hw = hw.replace(f'name="{name}"\n', f'name="{name}"\nirq={irq}\n')
        else:
            hw = hw.replace(f"frame_bytes={n},baud=115200,idle=1","baud=115200")
    files[HW] = hw
    return files, n, 2*(3 if rust else 2)-2*int(transport=="poll"), 0, 0


def one(path,key):
    files, size, main, d3, short = inputs(path,key)
    negative = 0
    if key == "uart_frames":
        path.mkdir()
        for name,body in files.items():
            (path/name).write_text(body,"utf8")
        for name,existing,replacement,reason in [
            (HW,"frame_bytes=512","frame_bytes=64","65..4096"),
            (HW,"frame_bytes=512","frame_bytes=4097","65..4096"),
            (HW,"idle=1, dma_rx=1, ","","frame_bytes requires"),
            (HW,"idle=1","dma_circular=1","frame_bytes requires"),
            (SYS,',"dma"',"","DMA"),
            (SYS,"exclusive=true","exclusive=false","DMA")
        ]:
            (path/name).write_text(files[name].replace(existing,replacement),"utf8")
            command("validate",path,reject=reason)
            (path/name).write_text(files[name],"utf8")
            negative += 1
    altered = key in ("h743_mixed","g474_poll","uart_frames")
    check = ("FRAME_PLAN",[0,4,8,12,15],"frame allocation table mismatch") if altered else None
    result = build(path,files,check,record=altered)
    out = path/".ss/build"
    img = json.loads((out/"image.json").read_bytes())
    symbols = subprocess.check_output(["arm-none-eabi-nm",out/"firmware.elf"]).decode().splitlines()
    names = {s.split()[-1] for s in symbols if s.split()}
    for name, active in (("ss_frame_staging",main),("ss_table_FRAME_PLAN",size),
                         ("ss_driver_bus_frame_start",size),("ss_driver_bus_frame_read_try",size)):
        need((name in names)==bool(active), (key, name, active))
    stride = (size+31)//32*32
    pool = img["frame_layout"]
    need(pool["main_bytes"]==stride*main and pool["d3_bytes"]==stride*d3, pool)
    chunks = [v for row in pool["windows"] for v in row[2:] if v!=0xffffffff]
    need(all(row[1]==size for row in pool["windows"]) and sorted(chunks)==
         [i*stride for i in range(main)] + [0x80000000+i*stride for i in range(d3)],pool)
    need((img["frame_staging"] or {}).get("bytes",0)==stride*main, "main size")
    total = stride*d3+64*short
    need((img["bdma_staging"] or {}).get("bytes",0)==total and
         img["ram"]["loaded_or_reserved"]+total==result["ram"],"RAM accounting")
    if d3:
        need(img["bdma_staging"]["address"]==0x38000000 and img["cache"]["data_requested"], "D3/cache")
    result.update(layout=pool, sram4_bytes=total, config_rejections=negative,
                  sram4_rejections=reject_image(path) if key=="h743_mixed" else 0)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--jobs",type=int,default=3)
    args = parser.parse_args()
    suite(CASES,one,args.out,args.jobs)
