"""Read-only checks for the private STM32G474RE mixed-load application fixture.

This validates *one* board layout with a resident 32 KiB loader and a 224 KiB
application slot. It does not implement an updater, install anything, grant
device access, check the loader or turn CPU modelling into board evidence.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile

BASE = 0x08008000
SLOT_END = 0x08040000
APP_END = 0x08028000
STACK = 0x2000C000
MARKER = 0x20014000
IRQ_COUNT = 102


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def symbols(elf):
    dump = subprocess.check_output(["arm-none-eabi-nm", "-n", str(elf)], text=True)
    return {n: int(a, 16) for a, n in re.findall(r"(?m)^([0-9a-fA-F]{8}) . (\w+)$", dump)}


def check_binary(binary, names):
    require((IRQ_COUNT + 16)*4 <= len(binary) <= APP_END-BASE <= SLOT_END-BASE, "extent")
    vectors = struct.unpack_from("<118I", binary)
    require(vectors[0] == STACK == names.get("__msp_top"), "stack top")
    require(names.get("__msp_floor") == STACK-16384, "stack reservation")
    require(0x20000000 < names.get("__stacks_end", 0) <= STACK-16384, "handler overlap")
    require(vectors[1] == names["Reset_Handler"] | 1, "entry")
    for vector in vectors[1:]:
        require(not vector or vector & 1 and BASE + len(vectors)*4 <= vector-1 < BASE + len(binary),
                "vector outside executable application")
    for n in range(IRQ_COUNT):
        fn = "ss_budget_irq" if n == 50 else "ss_arch_irq"
        require(vectors[n + 16] == names[fn] | 1, f"IRQ {n}")
    require(names["ss_arch_irq"] != names["ss_budget_irq"], "budget handler alias")
    for key in ("Bench_Prepare", "Bench_Start", "Bench_Service", "FlashOta_Begin",
                "FlashOta_Write", "FlashOta_ValidateAndCommitPending", "FlashOta_Reboot"):
        require(BASE <= names.get(key, 0) < BASE+len(binary), key)
    for prefix in ("Boot_", "FlashOta_InstallPending", "ConsumerBoard_", "MoteusBus_", "HAL_FDCAN",
                   "MotionProgram_", "Rs485_", "MotorScan_", "HAL_CAN", "Unitree_"):
        require(not any(k.startswith(prefix) for k in names), prefix + " not part of the fixture")


def inspect(build):
    image, report, partitions, devices = [
        json.loads((build / (name + ".json")).read_bytes())
        for name in ("image", "report", "partitions", "devices")]
    require(image == report["image"] and report["status"] == "PROTECTED", "split or stale report")
    require(report["mode"] == image["mode"] == "Protected" and report["mcu"] == "STM32G474RET6" and
            report["simulation"] is False and report["lean"]["theorems"] == 165 and
            image["outcome"] == "IMAGE_CONSISTENT", "wrong proof, mode, target, or image")
    flash, ram, clocks = image["flash"], image["ram"], image["clock_tree"]
    require(flash["base"] == BASE and BASE+flash["capacity"] == APP_END, "wrong application address")
    require(ram["base"] == 0x20000000 and ram["base"]+ram["capacity"] == MARKER, "mailbox overlap")
    require((clocks["cpu_hz"], clocks["apb1_hz"], clocks["budget_hz"]) ==
            (80_000_000, 20_000_000, 40_000_000), "core, UART, or timer clock")
    require(devices == [] and image["interrupts"] == IRQ_COUNT, "additional device grants")
    require([(x["app"], x["flash"], x["flash_bytes"], x["ram"], x["ram_bytes"]) for x in partitions] ==
            [("worker", 0x08026000, 8192, 0x20010000, 16384),
             ("supervisor", 0x08024000, 8192, 0x2000C000, 16384)], "wrong partition map")
    for kind in ("bin", "elf", "hex"):
        require(sha(build/("firmware."+kind)) == image[kind + "_sha256"], "stale " + kind)
    binary = (build/"firmware.bin").read_bytes()
    require(len(binary) == flash["raw_bin_bytes"] and len(binary) <= flash["capacity"], "bad raw size")
    elf = build/"firmware.elf"
    syms = symbols(elf)
    check_binary(binary, syms)
    require(symbols(build/"app_1/app.elf").get("s_mix_report") == STACK, "telemetry location")
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)/"app.bin"
        subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", elf, dest], check=True)
        require(dest.read_bytes() == binary, "ELF byte mismatch")
    result = dict(schema=1, mcu=report["mcu"], mode="Protected", application_start=BASE,
                  slot_end=SLOT_END, programmed=flash["programmed_bytes"], payload=len(binary),
                  ram=ram["all_banks_bytes"], model_theorems=report["lean"]["theorems"],
                  elf=sha(elf), binary=sha(build/"firmware.bin"), offline="PASS", physical="NOT RUN")
    tests = 0
    for offset, wrong in ((0, STACK-4), (4, 0x08000001), (4, BASE+1024),
                          (8, APP_END+1), (4*(16+38), 0), (4*(16+50), syms["ss_arch_irq"]|1)):
        changed = bytearray(binary)
        struct.pack_into("<I", changed, offset, wrong)
        try:
            check_binary(changed, syms)
        except ValueError:
            tests += 1
        else:
            raise ValueError("mutated image accepted")
    result["rejected_mutations"] = tests
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="local fixture .ss/build directory")
    print(json.dumps(inspect(parser.parse_args().build), indent=2))
