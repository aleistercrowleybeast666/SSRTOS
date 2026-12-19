"""RAM and ROM boots with the Espressif machine models. No physical I/O."""
from pathlib import Path
import hashlib
import json
import os
import struct
import subprocess
import tempfile

from editor import run, ROOT

VERIFIER = Path(os.environ.get("SSRTOS_VERIFIER", ROOT / "target/debug/ss-verify"))


def tamper(p, chip):
    out = p / ".ss/simulation"
    path = out / "firmware.bin"
    original = path.read_bytes()

    def reject(blob, error, file=path):
        file.write_bytes(blob)
        result = subprocess.run([VERIFIER, p, "simulation"], capture_output=True, timeout=10)
        assert result.returncode == 4 and error in result.stderr, (result, error)

    def changed(offset, rehash=True, checksum=False):
        data = bytearray(original)
        data[offset] ^= 1
        if checksum:
            data[-33] ^= 1
        if rehash:
            data[-32:] = hashlib.sha256(data[:-32]).digest()
        return data

    reject(changed(12), b"header")
    reject(changed(4), b"header")
    reject(changed(24), b"address")
    reject(changed(28), b"length")
    # Correct XOR checksum and SHA256 are insufficient for image consistency.
    reject(changed(32, checksum=True), b"payload")
    second = 32 + struct.unpack_from("<I", original, 28)[0]
    reject(changed(second + 8, checksum=True), b"payload")
    reject(changed(-33), b"checksum")
    reject(changed(-1, rehash=False), b"SHA256")
    reject(original[:-1], b"padding")
    reject(original + b"\x00", b"padding")
    path.write_bytes(original)
    elf = out / "firmware.elf"
    raw = bytearray(elf.read_bytes())
    start = struct.unpack_from("<I", raw, 28)[0]
    size, n = struct.unpack_from("<HH", raw, 42)
    for at in range(start, start + n * size, size):
        if struct.unpack_from("<I", raw, at)[0] == 1 and struct.unpack_from("<I", raw, at+24)[0] == 5:
            pos = struct.unpack_from("<I", raw, at+4)[0]
            if chip == "ESP32C3":
                raw[pos + 256 + 4] ^= 1
                reject(raw, b"vector target", elf)
            return
    raise AssertionError("missing executable PT_LOAD")


def check(directory, chip):
    p = directory / chip
    inspect = run("port", "new", p, "--mcu", chip, "--level", "arch")["inspection"]
    assert inspect["configuration_valid"] and not inspect["hardware_verified"]
    assert "platform/esp32" in inspect["candidates"]
    for action in ("flash", "monitor", "debug"):
        run(action, p, error="SS722")
    config = p / "system.toml"
    text = config.read_text()
    for old, new, code in [
        ('"Standard"', '"Protected"', "SS407"),
        ('tick_hz = 1000', 'tick_hz = 512', "SS330"),
        ('cpu = 0', 'cpu = 2', "SS308"),
    ]:
        assert old in text
        config.write_text(text.replace(old, new, 1))
        run("validate", p, error=code)
    config.write_text(text)
    run("build", p)
    real = run("verify", p)
    info = run("report", p)
    assert real["status"] == "STANDARD_EXPERIMENTAL" and not real["hardware_verified"]
    assert not real["verified_protected"] and not info["simulation"]
    image = info["image"]
    assert image["flash"]["rom_boot_image"] and image["flash"]["base"] == 0
    assert image["ram"]["iram_loaded"] > 256 and image["ram"]["dram_capacity"] > 16384
    assert b"PASS SSRTOS" not in (p / ".ss/build/firmware.bin").read_bytes()
    print("PASS", chip, "C/Rust build, ROM image, memory split, configuration and hardware denials", flush=True)
    sim = run("port", "test", p)["simulation"]["simulation"]
    assert "(ram boot)" in sim and "(rom boot)" in sim
    out = p / ".ss/simulation"
    cpu = json.loads((out / "cpu.json").read_bytes())
    assert not cpu["wireless_enabled"] and cpu["wcet"] is None and not cpu["migration"]
    assert not (out / "simulated-flash.img").exists()
    rom = (out / "qemu-rom.log").read_bytes()
    assert b"ESP-ROM" in rom and b"entry " in rom and b"PASS SSRTOS" in rom, rom[:600]
    assert b"PASS SSRTOS" in (out / "qemu-ram.log").read_bytes()
    assert run("verify", p, "--simulation")["bin_sha256"] != real["bin_sha256"]
    print("PASS", chip, "ESP QEMU ELF loader and on-chip ROM simulation with temporary flash", flush=True)
    tamper(p, chip)
    print("PASS", chip, "malformed headers, length, address, payload, XOR, hash, truncation and trailer rejected", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ESP boot ") as name:
        check(Path(name), "ESP32C3")
