"""Pin routes, staged interface manifests, ABI trimming and linked-image rejection tests."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from device_grants import board, grant, project
from editor import ROOT, run
from stepped_build import check_features, reject_changes
from image_check import alter
from packages import attach, store

BUS = {"ss_driver_" + name for name in ("spi_start", "i2c_start", "bus_poll_try", "bus_cancel")}
RX = {"ss_driver_uart_read_try"}


def hardware(family, buses, uart):
    names = buses + ([uart] if uart else [])
    raw = board(family, " ".join(names), family != "f103")
    if family == "f407":
        raw = raw.replace("VGT6", "VET6").replace("1048576", "524288")
    if family == "g474":
        raw = raw.replace("RET6", "RCT6").replace("524288", "262144")
    raw = raw.replace("settings={init=1}", "settings={init=1,stepped=1}", len(buses))
    if uart:
        irq = 37 if uart == "USART1" else 38
        raw = raw.replace(f'name="{uart}"', f'name="{uart}"\nirq={irq}')
        raw = raw.replace("settings={init=1}", "settings={init=1,rx_irq=1,baud=115200}")
    return raw


def configuration(path, family, buses, uart):
    hw = hardware(family, buses, uart)
    rights = [grant(n, "read write", 0 if n == "SPI1" else 0x48, exclusive=True) for n in buses]
    if uart:
        rights.append(grant(uart, "read write dma" if "dma=" in hw else "read write", exclusive=True))
    project(path, hw, rights)
    run("validate", path)
    run("test", path, error="SS512")


def invalid(path):
    spi = hardware("f407", ["SPI1"], None)
    i2c = hardware("f407", ["I2C1"], None)
    rx = hardware("f407", [], "USART2")
    unreadable = [grant("USART2", "write", exclusive=True)]
    reader = [grant("USART2", "read", exclusive=True)]
    both = board("f407", "USART1 USART2", False)
    both = both.replace('name="USART1"', 'name="USART1"\nirq=37')
    both = both.replace('name="USART2"', 'name="USART2"\nirq=38')
    both = both.replace("init=1", "init=1,rx_irq=1")
    for hw, perms in [
        (spi.replace("stepped=1", "stepped=2"), []),
        (spi.replace("init=1", "init=0"), []),
        (spi.replace("stepped=1", "stepped=1,internal_test=1"), []),
        (spi.replace("stepped=1", "stepped=1,rx_irq=1"), []),
        (i2c.replace("stepped=1", "stepped=1,bus_clear=1"), []),
        (i2c.replace("stepped=1", "stepped=1,internal_test=1"), []),
        (rx.replace("rx_irq=1", "rx_irq=2"), reader),
        (rx.replace("irq=38", ""), reader),
        (rx.replace("irq=38", "irq=37"), reader),
        (rx.replace('pins=["PA2", "PA3"]', "pins=[]"), reader),
        (rx.replace("rx_irq=1", "rx_irq=1,internal_test=1"), reader),
        (rx, []), (rx, unreadable), (rx, [grant("USART2", "read")]),
        (both.replace("irq=37", "irq=36"), reader + [grant("USART1", "read", exclusive=True)]),
    ]:
        project(path, hw, perms)
        run("validate", path, error="SS208")
    # Multiple active RX lines are supported with distinct checked interrupts.
    project(path,both,reader+[grant("USART1", "read", exclusive=True)])
    run("validate",path)
    for k in ("tickless=true\nenforce_permissions=true", "enforce_permissions=false"):
        project(path, spi, [grant("SPI1", "read write")])
        system = path / "system.toml"
        store(system, system.read_text().replace("enforce_permissions=true", k))
        run("validate", path, error="SS208")
    project(path, rx, reader, [grant("USART2", "write")])
    run("validate", path, error="SS316")
    print("PASS 18 staged route, IRQ, ownership and clock refusals", flush=True)


def manifests(path):
    def isolated(hw, grants):
        project(path, hw, grants)
        file = path / "system.toml"
        source = file.read_text().replace("[kernel]", "[kernel]\nmpu=true")
        store(file, source.replace("[[apps]]", "[[apps]]\nflash_bytes=16384\nram_bytes=8192"))

    base = """format=1
name="chip"
version="1.0.0"
license="NOASSERTION"
targets=["STM32F407VET6"]
sources=["chip.c"]
conditions=["test registration only"]
[[requires]]
"""
    for device, op, old, endpoint in [
            ("SPI1", "spi_start", "spi_transfer_word", 0),
            ("I2C2", "i2c_start", "i2c_read", 72),
            ("USART2", "uart_read_try", None, 0)]:
        hw = hardware("f407", [device] if old else [], None if old else device)
        isolated(hw, [])
        store(path / "chip.c", "void Chip_Test(void) {}\n")
        manifest = (base + f'device="{device}"\ninterface="{op}"\nfirst={endpoint}\n'
                    f'last={endpoint}\nexclusive=true\n')
        cfg = path / "driver.toml"
        # Validate the complete app, including the mandatory exclusive UART reader.
        if not old:
            isolated(hw, [grant(device, "read", exclusive=True)])
        store(cfg, manifest)
        plan = attach(path, "driver.toml", "test0", "--grant")
        if old:
            cap, = plan["added_permissions"]
            assert cap == dict(device=device, first=endpoint, last=endpoint, exclusive=True,
                               rights=["read", "write"])
            store(cfg, manifest.replace(op, old))
        else:
            assert plan["added_permissions"] == []
            store(cfg, manifest.replace("exclusive=true", "exclusive=false"))
        attach(path, "driver.toml", "test0", "--grant", error="SS338")
        store(cfg, manifest)
        legacy = hw.replace("stepped=1", "stepped=0").replace("rx_irq=1", "rx_irq=0")
        isolated(legacy, [])
        attach(path, "driver.toml", "test0", "--grant", error="SS338")
    print("PASS staged package grants and interface/path mismatch refusals", flush=True)


def corrupt(path):
    output = path / ".ss/build"
    original = (output / "firmware.elf").read_bytes()
    verifier = ROOT / "target/debug/ss-verify"
    subprocess.run([verifier, path], capture_output=True, check=True)
    cases = [("ss_table_DEVICES", i * 16 + 8, b"device table mismatch") for i in range(4)]
    cases += [(label, 2, b"unexpected Thumb SVC instruction") for label in sorted(BUS | RX)]
    for label, offset, issue in cases:
        alter(output, original, label, offset)
        failed = subprocess.run([verifier, path], capture_output=True)
        assert failed.returncode == 4 and issue in failed.stdout + failed.stderr, failed
    print("PASS four altered peripheral flags and five altered SVC opcodes refused", flush=True)


def linked(path, expected):
    image = run("build", path)
    checked = run("verify", path)
    assert image["image"] == checked["image"] == "IMAGE_CONSISTENT"
    assert not checked.get("hardware_verified", False)
    check_features(image, bus=bool(expected & BUS), rx=bool(expected & RX))
    elf = path / ".ss/build/firmware.elf"
    symbols = set(subprocess.check_output(["arm-none-eabi-nm", elf], text=True).split())
    assert symbols & (BUS | RX) == expected
    print("PASS", path.name, image["flash_programmed"], "Flash", image["ram_reserved"], "RAM", flush=True)


def main(base, matrix):
    invalid(base / "invalid")
    manifests(base / "manifest")
    sample = base / "sample"
    run("new", sample, "stepped_io")
    run("validate", sample)
    run("test", sample, error="SS512")
    if matrix:
        linked(sample, BUS | RX)
        reject_changes(sample)
        corrupt(sample)
    for family, buses, uart in [
        ("f103", ["SPI1", "I2C1", "I2C2"], "USART2"), ("f407", ["I2C2"], None),
        ("g474", [], "USART2"), ("h743", [], "USART2"),
        ("f103", [], "USART1"), ("f407", [], "USART1"), ("h743", [], "USART1"),
    ]:
        path = base / f"{family}_{uart}"
        configuration(path, family, buses, uart)
        if matrix:
            linked(path, (BUS if buses else set()) | (RX if uart else set()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="store_true")
    with tempfile.TemporaryDirectory(prefix="ss-serial-", dir=ROOT / "target") as temp:
        main(Path(temp), parser.parse_args().matrix)
