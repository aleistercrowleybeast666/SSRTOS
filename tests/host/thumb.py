"""Exercise reference CPU images, SVC layout and entry code. No hardware."""
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from editor import ROOT, run

VERIFIER = Path(os.environ.get("SSRTOS_VERIFIER", ROOT / "target/debug/ss-verify"))
PROFILES = {
    "m0": ("QEMU_NRF51", "cortex-m0", "microbit", 32),
    "m0plus": ("ARM_M0PLUS_REF", "cortex-m0plus", "microbit", 32),
}


def crosscheck(project, name, template):
    mcu, cpu, machine, count = PROFILES[name]
    run("new", project, template)
    ref = ROOT / "examples" / name
    (project / "hardware.toml").write_bytes((ref / "hardware.toml").read_bytes())
    result = run("port", "check", project)
    assert result["configuration_valid"] and result["hardware_status"] == "UNKNOWN"
    assert result["profile"]["cpu"] == cpu and result["profile"]["mcu"] == mcu
    assert "platform/stm32" not in result["candidates"] and result["database"] == {}
    for command in ("flash", "monitor", "debug"):
        run(command, project, error="SS722")
    hw = project / "hardware.toml"
    original = hw.read_bytes()
    hw.write_bytes(original + b'\n[pins]\nPA0 = "LED"\n')
    run("validate", project, error="SS207")
    hw.write_bytes(original)
    config = project / "system.toml"
    raw = config.read_bytes()
    config.write_bytes(raw.replace(b"[kernel]", b"[kernel]\nmpu = true"))
    run("validate", project, error="SS305")
    config.write_bytes(raw)
    report = run("test", project)
    assert machine in report["simulation"] and "RESULT 0 FAULTS 0" in report["simulation"]
    assert "THREAD 0 " in report["simulation"] and "THREAD 1 " in report["simulation"]
    assert run("verify", project, "--simulation")["image"] == "IMAGE_CONSISTENT"
    out = project / ".ss/simulation"
    data = json.loads(subprocess.check_output([VERIFIER, project, "simulation"]))
    assert data["cpu"] == cpu and data["interrupts"] == count
    elf = out / "firmware.elf"
    vectors = (out / "firmware.bin").read_bytes()[:4*(16+count)]
    assert struct.unpack_from("<II", vectors) == (data["ram"]["base"]+data["ram"]["capacity"], data["entry"])
    attrs = subprocess.check_output(["arm-none-eabi-readelf", "-A", elf])
    reserved = (4,5,6,7,8,9,10,12,13)
    assert b"Tag_THUMB_ISA_use: Thumb-1" in attrs and b"Tag_FP_arch" not in attrs, attrs
    for i in reserved:
        assert struct.unpack_from("<I", vectors, i*4)[0] == 0
    raw = elf.read_bytes()
    op1 = bytes.fromhex("03 b4 01 20 84 46 03 bc 01 df 70 47")
    assert raw.count(op1) == 1
    assert raw.count(vectors) == 1
    # Change a register, immediate, and a reserved vector independently.
    for start, indexes, why in [(raw.index(op1), (0, 2, 4, 6, 8, 10), b"Thumb SVC"),
                                (raw.index(vectors), (16, 24, 48), b"reserved vector")]:
        for offset in indexes:
            damaged = bytearray(raw)
            damaged[start+offset] ^= 1
            elf.write_bytes(damaged)
            result = subprocess.run([VERIFIER, project, "simulation"], capture_output=True)
            assert result.returncode == 4 and why in result.stderr, result.stderr
    elf.write_bytes(raw)
    assert run("verify", project, "--simulation")["elf_sha256"] == data["elf_sha256"]
    print(f"PASS {cpu} {template} threads, ABI, reserved vectors, 9 rejections, {machine}", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="SSRTOS Thumb-1 ") as tmp:
        for cpu in PROFILES:
            for sample in ("m0", "m0plus", "ipc"):
                crosscheck(Path(tmp) / (cpu+"_"+sample), cpu, sample)
