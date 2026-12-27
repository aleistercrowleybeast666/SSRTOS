"""Validate application grants against real board routes and re-check the linked authority tables."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib

from editor import CLI, ROOT, run
from image_check import alter

PROFILES = dict(f407="stm32f407vg", f103="stm32f103c8", g474="stm32g474re", h743="stm32h743zi")


def board(profile, names, dma=True):
    base = ROOT / ("examples/minimal" if profile == "f407" else "tests/hardware/" + profile)
    header = (base / "hardware.toml").read_text().split("[pins]")[0]
    db = tomllib.loads((ROOT / "platform/database" / (PROFILES[profile] + ".toml")).read_text())
    pins, entries = {}, []
    db["GPIOB"] = dict(pins=dict(PB0="GPIO_Input", PB1="GPIO_Output", PB3="GPIO_Output"))
    for name in names.split():
        spec = db[name]
        pads = spec["pins"] if name != "FDCAN1" else {}
        if name == "ADC1" and profile in ("f103", "f407"):
            pads = {"PA1": "ADC1_IN1"}
        # The database includes alternative pads for each signal. Exercise the
        # default one-bit card bus and a single non-overlapping H743 NOR route.
        if name in ("SDIO", "SDMMC1"):
            pads = {pin: pads[pin] for pin in ("PC8", "PC12", "PD2")}
        if name == "QUADSPI":
            pads = {pin: pads[pin] for pin in ("PG6", "PF10", "PF8", "PF9", "PF7", "PF6")}
        assert pins.keys().isdisjoint(pads)
        pins.update(pads)
        extra = ",vrefint=1" if name in ("ADC1", "ADC3") else ""
        route = f'\ndma="{spec["dma"]}"' if dma and "dma" in spec else ""
        entries.append(f'[[devices]]\nname="{name}"\npins={json.dumps(list(pads))}{route}\nsettings={{init=1{extra}}}')
    return header + "\n[pins]\n" + "".join(f'{p}="{s}"\n' for p, s in pins.items()) + "\n".join(entries) + "\n"


def grant(device, rights, a=0, b=None, exclusive=False):
    bits = json.dumps(rights.split())
    ex = str(exclusive).lower()
    return f'{{device="{device}",rights={bits},first={a},last={a if b is None else b},exclusive={ex}}}'


def project(path, hw, permissions, peer=None):
    path.mkdir(exist_ok=True)
    (path / "hardware.toml").write_text(hw, encoding="utf-8", newline="\n")
    source = (ROOT / "examples/minimal/blink.c").read_text()
    sys_config = """version=1
name="grantcheck"
mode="Standard"
[kernel]
tick_hz=1000
enforce_permissions=true
[build]
lean=true
opt="s"
lto=false
"""
    for i, grants in enumerate([permissions] + ([] if peer is None else [peer])):
        rows = ",\n    ".join(grants)
        sys_config += f"""
[[apps]]
name="test{i}"
sources=["work{i}.c"]
threads=[{{entry="Probe{i}_Run",priority={5+i},stack_bytes=1024}}]
permissions=[
    {rows}
]
"""
        (path / f"work{i}.c").write_text(source.replace("Blink_Run", f"Probe{i}_Run"), encoding="utf-8")
    (path / "system.toml").write_text(sys_config, encoding="utf-8", newline="\n")


def samples():
    yield "f407", "GPIOB USART2 SPI1 I2C1 I2C2 TIM2 ADC1 CAN1 FLASH SDIO", [
        grant("GPIOB", "read", 0, 1),
        grant("GPIOB", "read write", 3),
        grant("USART2", "read write dma"),
        grant("SPI1", "read write"),
        grant("I2C1", "read", 8, 119),
        grant("I2C2", "write", 60),
        grant("TIM2", "read configure manage reset", exclusive=True),
        grant("TIM2", "write", 1, exclusive=True),
        grant("ADC1", "read", 1),
        grant("ADC1", "read", 17),
        grant("CAN1", "read write", 0, 2047),
        grant("FLASH", "read", 0x08000000, 0x080fffff),
        *(grant("SDIO", "read write", n, exclusive=True) for n in (0, 8, 13, 41, 55)),
    ]
    yield "f407", "DAC USART1 TIM2", [grant("DAC", "write", 1), grant("USART1", "write"),
                                    grant("TIM2", "read"), grant("TIM2", "write", 1)]
    yield "f103", "USART2 TIM2 FLASH", [grant("USART2", "read"), grant("TIM2", "write", 1),
                                       grant("FLASH", "read", 0x0800fffc, 0x0800ffff)]
    yield "f103", "USART1 USART2 SPI1 I2C1 I2C2 ADC1 TIM2 FLASH", [
        grant("USART1", "read write"), grant("USART2", "write"),
        grant("SPI1", "read write"), grant("I2C1", "read", 8, 119),
        grant("I2C2", "write", 60), grant("ADC1", "read", 1),
        grant("ADC1", "read", 17), grant("TIM2", "read"),
        grant("FLASH", "read", 0x0800fffc, 0x0800ffff)]
    yield "g474", "FDCAN1 TIM1 ADC1 USART2", [
        grant("FDCAN1", "read", 0x123, exclusive=True),
        grant("FDCAN1", "write", 0, 2047, True),
        grant("TIM1", "read"), grant("TIM1", "write", 1),
        grant("ADC1", "read", 1, 2), grant("ADC1", "read", 18),
        grant("USART2", "write dma")]
    yield "h743", "FDCAN1 TIM1 ADC3 QUADSPI SDMMC1 USART2", [
        grant("FDCAN1", "read write", 0x123), grant("TIM1", "write", 1),
        grant("ADC3", "read", 19), grant("QUADSPI", "read", 0, 64),
        grant("SDMMC1", "read write", 8), grant("USART2", "write dma")]


def reject(path):
    cases = 0

    def invalid(hw, permissions, peer=None):
        nonlocal cases
        project(path, hw, permissions, peer)
        issue = run("validate", path, error="SS316")["diagnostic"]
        assert "permissions[" in issue["field"] and issue["line"] > 0
        cases += 1

    hw = board("f407", next(samples())[1])
    invalid(hw.replace("init=1", "init=0", 1), [grant("GPIOB", "read", 0)])
    invalid(board("f407", "USART2", False), [grant("USART2", "write dma")])
    invalid(hw, [grant("GPIOB", "read", 0, 1, True)], [grant("GPIOB", "write", 3, exclusive=True)])
    invalid(hw, [grant("TIM2", "read", exclusive=True), grant("TIM2", "write", 1)])
    invalid(hw, [grant("USART2", "read")], [grant("USART2", "write", exclusive=True)])
    invalid(hw, [grant("USART2", "read", exclusive=True)], [grant("USART2", "write")])
    for name, rights, *args in [
        ("GPIOB", ""), ("GPIOB", "read read"), ("GPIOB", "write", 0),
        ("GPIOB", "read", 0, 3), ("GPIOB", "read", 1, 0xffffffff), ("GPIOB", "read", 3, 1),
        ("GPIOB", "configure"), ("GPIOB", "reset"), ("GPIOB", "manage"),
        ("GPIOB", "reset", 1, 1, True), ("USART2", "read", 2),
        ("USART2", "write dma", 0, 1), ("USART2", "read dma"),
        ("SPI1", "read"), ("SPI1", "read write", 1), ("I2C1", "write", 7),
        ("I2C2", "read", 120), ("I2C1", "write", 8, 0x78),
        ("CAN1", "write", 0x800), ("CAN1", "read", 0, 0x800),
        ("TIM2", "write"), ("TIM2", "read", 1), ("TIM2", "write", 2),
        ("TIM2", "read write", 0, 1), ("ADC1", "write", 1), ("ADC1", "read", 2),
        ("FLASH", "read", 0x8000001, 0x8000003), ("FLASH", "read", 0x8000000, 0x8000002),
        ("FLASH", "read", 0x8000000, 0x8100003), ("FLASH", "write", 0x8000000, 0x8000003),
        ("SDIO", "read write", 24), ("SDIO", "read write", 0, 8),
        ("SDIO", "read", 13), ("SDIO", "write", 41), ("MISSING", "read"),
    ]:
        invalid(hw, [grant(name, rights, *args)])
    compact = board("f103", "USART1 USART2 SPI1 I2C1 I2C2 ADC1")
    for name, rights, address in [
        ("ADC1", "read", 0), ("ADC1", "read", 16), ("ADC1", "read", 18),
        ("SPI1", "read write", 1), ("I2C2", "read", 120),
        ("USART2", "write dma", 0), ("USART1", "write dma", 0)
    ]:
        invalid(compact, [grant(name, rights, address)])
    invalid(compact.replace(",vrefint=1", ""), [grant("ADC1", "read", 17)])
    for profile in ("g474", "h743"):
        for args in (("read", 0x124), ("read", 0x123, 0x124), ("write", 2048)):
            invalid(board(profile, "FDCAN1"), [grant("FDCAN1", *args)])
    for rights, ch in (("read", 1), ("write", 0), ("write", 2)):
        invalid(board("f407", "DAC"), [grant("DAC", rights, ch)])
    invalid(board("f407", "TIM2").replace('pins=["PA0"]', 'pins=[]'), [grant("TIM2", "write", 1)])
    invalid(board("h743", "QUADSPI"), [grant("QUADSPI", "read", 65)])
    invalid(board("h743", "QUADSPI"), [grant("QUADSPI", "write")])
    print(f"PASS {cases} invalid device grants and exact diagnostic positions", flush=True)


def linked(path):
    result = run("build", path)
    verify = run("verify", path)
    model = run("report", path)["lean"]
    assert result["image"] == verify["image"] == "IMAGE_CONSISTENT"
    assert model["facts"]["Endpoints"] >= 1 and model["facts"]["Grants"] >= 1
    assert "SS.cfgEndpoints0" in model["transitive_axioms"]
    assert verify["verification"]["status"] == "PASS" and verify["verification"]["scope"] == "artifact"
    print(f'PASS {path.name} post-link review, {model["facts"]["Endpoints"]} endpoint predicates', flush=True)
    if path.name != "f4070":
        return
    output = path / ".ss/build"
    original = (output / "firmware.elf").read_bytes()
    verifier = Path(os.environ.get("SSRTOS_VERIFIER", CLI.with_name("ss-verify" + CLI.suffix)))
    subprocess.run([verifier, path], capture_output=True, check=True)
    for delta in (0, 2, 4, 8, 12, 16):
        alter(output, original, "ss_table_GRANTS", delta)
        fail = subprocess.run([verifier, path], capture_output=True)
        assert fail.returncode == 4 and b"device authority mismatch" in fail.stdout + fail.stderr, fail
    print("PASS 6 independent table rejections, including endpoints, owner and exclusivity", flush=True)


def main(root, matrix):
    for i, (profile, names, perms) in enumerate(samples()):
        path = root / (profile + str(i))
        peer = [grant("GPIOB", "read", 1)] if not i else None
        project(path, board(profile, names), perms, peer)
        validated = run("validate", path)
        assert len(validated["system"]["apps"][0]["permissions"]) == len(perms)
        print(f"PASS {path.name} {len(perms)} permissions", flush=True)
    reject(root / "negative")
    if matrix:
        for i, (profile, _, _) in enumerate(samples()):
            linked(root / (profile + str(i)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="store_true")
    with tempfile.TemporaryDirectory(prefix="ss-grants-") as tmp:
        main(Path(tmp), parser.parse_args().matrix)
