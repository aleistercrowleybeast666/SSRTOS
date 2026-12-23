"""Cross-link each reference BSP, check ABI, replay CPU probes. No board access."""
from pathlib import Path
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile

from editor import run

ROOT = Path(__file__).resolve().parents[2]
VERIFIER = Path(os.environ.get("SSRTOS_VERIFIER", ROOT / "target/debug/ss-verify"))
# Do not derive these expectations from ss catalog.
PARTS = {
    "f103": ("STM32F103C8T6", "cortex-m3", 43, 8, 64, 0x20000000, 20, "netduino2"),
    "g474": ("STM32G474RET6", "cortex-m4", 102, 16, 512, 0x20000000, 96, "netduinoplus2"),
    "h743": ("STM32H743ZIT6", "cortex-m7", 150, 64, 2048, 0x24000000, 512, "mps2-an500"),
}

def image(project, profile="build"):
    return json.loads(subprocess.run([VERIFIER, project, profile], check=True, capture_output=True).stdout)

def check_bsp(family, expected):
    part, cpu, irq, mhz, flash_k, ram_start, ram_k, machine = expected
    base = ROOT / "examples" / family
    board = ROOT / "tests/hardware" / family
    probe = ROOT / "tests/simulation" / family
    package = run("port", "check", base)
    chip = package["profile"]
    assert package["configuration_valid"] and package["hardware_status"] == "UNKNOWN"
    assert chip["clock_hz"] == mhz * 1_000_000 and chip["mcu"] == part
    assert chip["protected"] == (family in ("g474","h743")) and chip["simulation"] == machine
    assert run("doctor")["targets"][chip["target"]]
    assert run("build", base)["image"] == "IMAGE_CONSISTENT"
    verified = image(base)
    assert verified["cpu"] == cpu and verified["interrupts"] == irq
    assert verified["flash"]["capacity"] == flash_k * 1024 and verified["flash"]["base"] == 0x08000000
    assert verified["ram"]["capacity"] == ram_k * 1024 and verified["ram"]["base"] == ram_start
    assert run("verify", base)["elf_sha256"] == verified["elf_sha256"]
    out = base / ".ss/build"
    binary = (out / "firmware.bin").read_bytes()
    assert struct.unpack_from("<II", binary) == (ram_start + ram_k * 1024, verified["entry"])
    disassembly = subprocess.run(["arm-none-eabi-objdump", "-d", out/"firmware.elf"],
                                  check=True, capture_output=True, text=True).stdout
    fp_switch = re.search(r"\bvstm(db|ia)\w*\b.*\{(s16|d8)", disassembly) is not None
    assert fp_switch == bool(chip["fpu"]), part
    if family == "f103":
        assert not chip["mpu"] and not verified["fpu"]
        assert verified["flash"]["programmed_bytes"] < 4096
        assert verified["ram"]["loaded_or_reserved"] < 8192
        assert not re.search(r"\b(vmov|vldr|vstr|vpush|vpop|vldm|vstm|vmrs|vmsr)", disassembly)
    smoke = run("port", "test", base)["simulation"]
    assert "TICKS 3" in smoke["simulation"] and machine in smoke["simulation"]
    assert run("verify", base, "--simulation")["simulation"]
    live = run("test", probe)
    assert "RESULT 0 FAULTS 0" in live["simulation"]
    assert image(probe, "simulation")["simulation"]
    assert run("build", board)["image"] == "IMAGE_CONSISTENT"
    detail = image(board)
    if family in ("h743", "g474"):
        dma = detail["dma_staging"]
        assert dma["bytes"] == 64 and dma["address"] % 32 == 0
        assert ram_start <= dma["address"] <= ram_start + ram_k*1024 - 64
    if family == "h743":
        assert verified["cache"]["compiled"] and detail["dma_staging"]["coherency_required"]
        virtual = image(base, "simulation")
        assert not virtual["cache"]["compiled"] and virtual["flash"]["base"] == 0
        assert virtual["ram"]["base"] == 0x20000000
        assert not next(b for b in package["memory"] if b["name"]=="DTCM")["dma12"]
        assert len(package["memory"]) == 8
    assert run("flash", board)["dry_run"]
    run("test", board, error="SS512")
    print("PASS", part, "minimal, cross-link, ABI, GDB smoke,", live["simulation"].strip(),
          "and board build", verified["flash"]["programmed_bytes"], verified["ram"]["loaded_or_reserved"],
          flush=True)

def rejected_profile(family, expected, project):
    part = expected[0]
    run("port", "new", project, "--mcu", part, "--level", "family")
    assert run("validate", project)["hardware"]["mcu"] == part
    hw = project / "hardware.toml"
    system = project / "system.toml"
    raw, sys = hw.read_text(), system.read_text()
    def bad(file, base, old, new, code="SS203"):
        assert old in base
        file.write_text(base.replace(old, new), encoding="utf-8")
        run("validate", project, error=code)
        file.write_text(base, encoding="utf-8")
    bad(system, sys, '"Standard"', '"Protected"', "SS407" if family=="f103" else "SS401")
    bad(hw, raw, f"flash_bytes = {expected[4]*1024}", "flash_bytes = 9999999")
    bad(hw, raw, f"ram_bytes = {expected[6]*1024}", "ram_bytes = 8193")
    bad(hw, raw, f"cpu_hz = {expected[3]*1000000}", "cpu_hz = 101000000")
    sdram = "\n" + (ROOT / "tests/host/fixtures/sdram.toml").read_text()
    if family != "h743":
        hw.write_text(raw + sdram)
        run("validate", project, error="SS210")
        hw.write_text(raw)
    if family == "f103":
        bad(system, sys, "[kernel]", "[kernel]\nmpu = true", "SS305")
        bench = (ROOT / "tests/hardware/f103/hardware.toml").read_text()
        bad(hw, bench, "baud=115200", "baud=1000000", "SS208")
        bad(hw, bench, "period_us=50000", "period_us=65536", "SS208")
        bad(hw, bench, "irq = 38", "irq = 43", "SS205")
        bad(hw, bench, "PA2", "PA15", "SS208")
        bad(hw, bench, "USART2", "SDIO", "SS208")
    if family != "h743":
        bad(hw, raw, "icache = false", "icache = true", "SS209")
    if family == "h743":
        limited = raw.replace('ram_bank = "Main"', 'ram_bank = "DTCM"')
        hw.write_text(limited)
        run("validate",project,error="SS209")
        hw.write_text(limited.replace("ram_bytes = 524288","ram_bytes = 131072"))
        assert run("build",project)["image"] == "IMAGE_CONSISTENT"
        assert image(project)["ram"]["base"] == 0x20000000
        bench = (ROOT / "tests/hardware/h743/hardware.toml").read_text()
        bad(hw, bench, "ram_bytes = 524288", 'ram_bytes = 131072\nram_bank = "DTCM"', "SS208")
        bad(hw, bench, "DMAMUX1_Request44", "DMAMUX1_Request27", "SS208")
        for key, val in [("width = 16","width = 24"), ("refresh_window_us = 64000","refresh_window_us = 7"),
                         ("trp_ns = 20","trp_ns = 550"), ("rows = 12","rows = 14")]:
            bad(hw, raw+sdram, key, val, "SS210")
        hw.write_text(raw.replace("dcache = false", "dcache = true") + sdram)
        generated = run("port", "generate", project)
        plan = generated["inspection"]["sdram"]
        assert plan == json.loads((project/".ss/port/sdram.json").read_bytes())
        assert plan["bytes"] == 8388608 and plan["linked_bytes"] == 0 and not plan["startup_enabled"]
        assert plan["sdrtr_count"] == 480 and plan["sdcmr_sequence"] == [17,18,243,278548]
        applied = run("import-ioc", ROOT / "tests/host/fixtures/h743.ioc",project,
                      "--enable", "USART2,SDMMC1,FDCAN1", "--apply")
        assert applied["applied"] and applied["hardware"]["dcache"]
        assert run("build",project)["image"] == "IMAGE_CONSISTENT"
        assert image(project)["dma_staging"]["coherency_required"]
        assert image(project)["sdram"] == plan and image(project)["ram"]["capacity"] == 524288
    if family == "g474":
        bench = (ROOT / "tests/hardware/g474/hardware.toml").read_text()
        bad(hw, bench, "external=0", "external=1", "SS208")
        bad(hw, bench, "0x123", "0x800", "SS208")
        bad(hw, bench, "DMAMUX1_Request27", "DMAMUX1_Request26", "SS208")
        bad(hw, bench, "ADC1_IN1", "ADC1_IN2", "SS208")
        bad(hw, bench, "period_us=20000", "period_us=65536", "SS208")
        hw.write_text(raw)
        source = ROOT / "tests/host/fixtures/g474.ioc"
        preview = run("import-ioc", source, project)
        assert preview["can_apply"] and not any(d["settings"]["init"] for d in preview["hardware"]["devices"])
        # A pin-only ADC is a single read on this legacy flat profile. An
        # explicit sequence or DMA still needs periodic ticks and permissions.
        for rule in ("ADC1.Resolution=ADC_RESOLUTION_10B", "Dma.ADC1.0.Instance=DMA1_Channel2",
                     "PA1.Signal=ADC12_IN2"):
            extra=project/"extra.ioc"
            extra.write_text(source.read_text()+"\n"+rule+"\n")
            review=run("import-ioc", extra, project, "--enable", "ADC1")
            assert not review["can_apply"] and review["conflicts"], review
        applied = run("import-ioc", source, project, "--enable", "ADC1,FDCAN1,TIM1,USART2", "--apply")
        assert not applied["adc_sequences"] and any("single-read" in w for w in applied["warnings"])
        assert applied["applied"]
        devices = {d["name"]: d for d in run("validate", project)["hardware"]["devices"]}
        assert devices["ADC1"]["settings"]=={"init":1} and devices["ADC1"]["pins"]==["PA0"]
        assert devices["FDCAN1"]["settings"]["external"] == 1 and devices["FDCAN1"]["irq"] == 21
        assert devices["TIM1"]["pins"] == ["PA8"] and devices["USART2"]["dma"].endswith("Request27")
        assert run("build", project)["image"] == "IMAGE_CONSISTENT"
    print("PASS", part, "rejected unsupported memory, clocks, features and profile")

def check_h743_mpu_and_dma(tmp):
    probe = ROOT/"tests/simulation/h743_mpu"
    assert "h743_mpu" in run("test", probe)["simulation"]
    out = probe/".ss/simulation"
    assert (out/"proof.json").exists()
    parts = json.loads((out/"partitions.json").read_bytes())
    assert parts[0]["ram"] == 0x2007E000 and parts[0]["flash"] == 0x1F8000
    assert run("verify", probe, "--simulation")["simulation"]
    assert "0x20000000" in (out/"report.md").read_text(encoding="utf-8")
    base = ROOT/"tests/hardware/h743"
    copy = tmp/"dma"
    copy.mkdir()
    for name in ("hardware.toml", "system.toml"):
        shutil.copyfile(base/name, copy/name)
    shutil.copytree(base/".ss/build", copy/".ss/build")
    elf = copy/".ss/build/firmware.elf"
    assert "DMA 独占缓冲区" in elf.with_name("report.md").read_text(encoding="utf-8")
    before = elf.read_bytes()
    assert b"ss_dma_staging" in before
    elf.write_bytes(before.replace(b"ss_dma_staging", b"xs_dma_staging"))
    result = subprocess.run([VERIFIER, copy], capture_output=True)
    assert result.returncode == 4 and b"missing allocation ss_dma_staging" in result.stderr, result
    print("PASS M7 MPU peer read, XN execution, kernel read and missing DMA allocation")

def reject_wrong_abi(tmp):
    base = ROOT / "examples/f103"
    copy = tmp / "tamper"
    copy.mkdir()
    for file in ("hardware.toml", "system.toml"):
        shutil.copyfile(base/file, copy/file)
    shutil.copytree(base/".ss/build", copy/".ss/build")
    elf = copy/".ss/build/firmware.elf"
    data = bytearray(elf.read_bytes())
    struct.pack_into("<I", data, 36, 0x05000400)  # ARM EABI V5 hard-float
    elf.write_bytes(data)
    test = subprocess.run([VERIFIER, copy], capture_output=True)
    assert test.returncode == 4 and b"ABI" in test.stderr
    print("PASS rejected incompatible EABI despite identical flash bytes")

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss-boards-") as tmp:
        for name, profile in PARTS.items():
            check_bsp(name, profile)
            rejected_profile(name, profile, Path(tmp) / name)
        reject_wrong_abi(Path(tmp))
        check_h743_mpu_and_dma(Path(tmp))
