"""C09 on F4-A. Correlate an isolated VCP frame with on-chip and SWD observations."""
from pathlib import Path
from collections import Counter
import importlib.util
import struct
import time

import alpha_support as c
import bench_sites as sites
import links
from alpha_support import require

# The host regression suite has a different adc.py on sys.path.
_spec = importlib.util.spec_from_file_location("alpha_adc", c.HERE / "adc.py")
adc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(adc)


def make(folder):
    adc.make(folder)
    hw = folder / "hardware.toml"
    links.write(hw, hw.read_text("ascii").split("[pins]")[0] + """[pins]
PA2 = "USART2_TX"
PA3 = "USART2_RX"

[[devices]]
name = "USART2"
pins = ["PA2","PA3"]
settings = { init = 1, baud = 115200 }
""")
    sys = folder / "system.toml"
    links.write(sys, sys.read_text("ascii").replace("adc_oled_witness", "adc_vcp_witness")
                .replace('device = "I2C2"', 'device = "USART2"').replace("first = 60, last = 60", "first = 0, last = 0"))
    witness = folder / "adc_witness.h"
    common = witness.read_text("ascii").split("/* Address 0x3c only.")[0]
    require("Witness_Compare(" in common and "Witness_Update(" not in common, "changed witness template")
    common = common.replace("oled_ok, oled_error, oled_attempts", "tx_bytes, tx_error, tx_attempts")
    links.write(witness, common + (c.HERE / "vcp/emit.inc").read_text("ascii"))


def verify(row):
    model, obs = row["program"]["model"], row["sample"]
    require(model == "STM32F407VET6" and row["program"]["mode"] == "Protected", "wrong VCP image")
    u = row["vcp"]
    require(len(u) == 27 and u[0] == 0x39564353 and u[26] == 0x21534356 and
            u[2] == 0 and adc.fnv(u[3:26]) == u[1] and adc.decode(u[3:26], model)["rounds"] == 549,
            "missing, corrupt or incomplete independent observation")
    w = obs["witness"]
    job = adc.decode(obs["words"], model)
    require(w[0] == 0x51ad4001 and w[9] == 0x51ad4002 and w[1] == job["rounds"] - 1 >= 575
            and w[2:4] == [0, 0] and w[4] == adc.fnv(obs["words"]) and w[5] == u[1]
            and w[6:8] == [108, 0] and 108 <= w[8] <= 4*(job["rounds"]-548)
            and w[10:] == u[3:26] and obs["reference"] == adc.REF, "firmware or VCP mismatch")
    require(obs["live_address"] == obs["address"] and len(obs["live"]) == 48, "symbol or sample size")
    return Counter(f"{state}/{'ok' if ref else 'bad'}" for state, ref in
                   (adc.live_label(x, model) for x in obs["live"]))


def execute(folder, mapping, output):
    import serial
    from serial.tools.list_ports import comports
    label = "F4-A"
    item = sites.validate(mapping)[label]
    fixture = c.describe(make)
    ctx = sites.bind(sites.context(folder, fixture, "f407ve", "s_bench_report", 23, "supervisor"), label, item)
    ports = [p.device for p in comports() if p.serial_number and p.serial_number.casefold() == item["probe"].casefold()]
    require(len(ports) == 1, "no unique paired virtual serial port")
    output.mkdir(exist_ok=False)
    with serial.Serial(port=None, baudrate=115200, timeout=0.25) as stream:
        stream.dtr = stream.rts = False
        stream.port = ports[0]
        stream.open()
        program = sites.program(ctx)
        c.write_new(output / "program.json", program)
        print("VCP image verified", program["elf"][:12], flush=True)
        stream.reset_input_buffer()
        wire = b""
        time.sleep(39)
        online = adc.live(folder, fixture, ctx["probe"], program)
        # Compilation and independent proof replay above can take longer on
        # a busy host. Always drain the frame buffered by the serial driver.
        deadline = time.monotonic() + 25
        while len(wire) < 108 and time.monotonic() < deadline:
            wire += stream.read(108-len(wire))
    print("frame length", len(wire), flush=True)
    time.sleep(.25)
    sites.check_live(ctx)
    snap = adc.snapshot(folder, fixture, ctx["probe"], program)
    frame = list(struct.unpack("<27I", wire)) if len(wire) == 108 and wire.startswith(b"SCV9") else []
    row = dict(program=program, vcp=frame, sample={**snap, **online})
    c.write_new(output / "observation.json", row)
    print("round", snap["words"][3], "transmit", snap["witness"][6:9])
    print("VCP matched", verify(row))
