"""RAM and ROM boots with the Espressif machine models. No physical I/O."""
from pathlib import Path
import hashlib
import json
import os
import struct
import subprocess
import tempfile
import time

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
            else:
                raw[pos + 0x700] ^= 1
                reject(raw, b"exception vector target", elf)
                raw[pos + 0x700] ^= 1
                raw[pos + 0x44c] ^= 1
                reject(raw, b"window vector", elf)
            return
    raise AssertionError("missing executable PT_LOAD")


def xtensa_runtime(p, out):
    # A deliberately corrupt copy is executed only in QEMU. Its f3 restore
    # instruction takes the *f2* slot instead. A live interrupted probe must
    # notice this, otherwise a PASS would not exercise FP preservation.
    root = Path(os.environ.get("SS_ESP_TOOLS", Path(os.environ.get("SS_TOOLS", "D:/Tools/Environment")) / "Espressif"))
    default = root / "qemu-xtensa-9.2.2_20250817/bin/qemu-system-xtensa.exe"
    qemu = os.environ.get("SS_ESP_QEMU_S3", default if default.exists() else "qemu-system-xtensa")
    src = (out / "firmware.elf").read_bytes()
    restore = bytes.fromhex("230055 330056 430057")
    assert src.count(restore) == 1
    altered = src.replace(restore, bytes.fromhex("230055 330055 430057"))
    flags = ["-M", "esp32s3", "-display", "none", "-monitor", "none", "-serial", "stdio",
             "-no-reboot", "-nic", "none"]
    direct = ["-device", "loader,addr=0x40380000,cpu-num=1", "-kernel", "probe.elf"]
    deterministic = ["-icount", "shift=4,align=off,sleep=off"]
    multi = ["-accel", "tcg,thread=multi"]

    def exercise(root, options, expected):
        with (root / "output.txt").open("wb") as output:
            child = subprocess.Popen([qemu, *flags, *options], cwd=root, stdin=subprocess.DEVNULL,
                                     stderr=subprocess.STDOUT, stdout=output)
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    log = (root / "output.txt").read_bytes()
                    if expected in log:
                        return
                    if child.poll() is not None or b"FAIL SSRTOS" in log and b"\n" in log.split(b"FAIL SSRTOS")[-1]:
                        break
                    if len(log) > 65536:
                        break
                    time.sleep(0.02)
                raise AssertionError((options, expected, log[:1400]))
            finally:
                child.kill()
                child.wait(timeout=10)

    with tempfile.TemporaryDirectory(dir=p.parent, prefix="s3_probe_") as name:
        work = Path(name)
        (work / "probe.elf").write_bytes(altered)
        exercise(work, deterministic + direct, b"FAIL SSRTOS ESP32-S3 00000081")
        print("PASS S3 context fault detected by the interrupted FPU/loop probe", flush=True)
        (work / "probe.elf").write_bytes(src)
        flash = (out / "firmware.bin").read_bytes().ljust(2097152, b"\xff")
        (work / "flash.img").write_bytes(flash)
        rom = ["-drive", "file=flash.img,if=mtd,format=raw,snapshot=on"]
        rounds = int(os.environ.get("SS_S3_REPEAT", "2"))
        assert 1 <= rounds <= 1000
        for i in range(rounds):
            exercise(work, multi + (rom if i % 2 else direct), b"PASS SSRTOS ESP32S3 ESP32-S3")
        print("PASS S3 parallel TCG executions", rounds, flush=True)


def check(directory, chip):
    p = directory / chip
    inspect = run("port", "new", p, "--mcu", chip, "--level", "arch")["inspection"]
    assert inspect["configuration_valid"] and inspect["hardware_status"] == "UNKNOWN"
    assert "platform/esp32" in inspect["candidates"]
    arch = "arch/xtensa" if chip == "ESP32S3" else "arch/riscv"
    assert arch in inspect["candidates"] and "arch/common" in inspect["candidates"]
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
    assert real["status"] == "STANDARD_EXPERIMENTAL" and real["verification"]["status"] == "PASS"
    assert real["verification"]["status"] == "PASS" and not info["simulation"]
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
    if chip == "ESP32S3":
        assert image["xtensa_windowed_abi"] and image["cores"] == 2
        assert image["ram"]["msp"] == 32768 and [t["cpu"] for t in cpu["threads"]] == [0,0,1,1]
        assert len(cpu["routes"]) == 2 and image["ram"]["thread_stacks"] == 16384
    rom = (out / "qemu-rom.log").read_bytes()
    assert b"ESP-ROM" in rom and b"entry " in rom and b"PASS SSRTOS" in rom, rom[:600]
    assert b"PASS SSRTOS" in (out / "qemu-ram.log").read_bytes()
    assert run("verify", p, "--simulation")["bin_sha256"] != real["bin_sha256"]
    print("PASS", chip, "ESP QEMU ELF loader and on-chip ROM simulation with temporary flash", flush=True)
    if chip == "ESP32S3":
        xtensa_runtime(p, out)
    tamper(p, chip)
    print("PASS", chip, "malformed headers, length, address, payload, XOR, hash, truncation and trailer rejected", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ESP boot ") as name:
        check(Path(name), "ESP32C3")
        check(Path(name), "ESP32S3")
