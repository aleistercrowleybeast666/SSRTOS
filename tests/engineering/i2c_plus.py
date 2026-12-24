"""Native I2C v2 Fast-mode Plus. These are target images, not pad measurements."""
import argparse
from pathlib import Path
import re

from arm_fixture import build, command, suite, need
import compact_dma
from bus_build import fixture
from event_build import CHIPS


def one(path, key):
    board, method = key.split("_")
    if method == "dma":
        files = compact_dma.fixture(path, "c031_i2c" if board == "c031" else key)
        members = ["I2C1"]
    else:
        files, devices = fixture(board, method == "irq")
        members = [k for k in devices if k.startswith("I2C")]
    need(members, key)
    # C031 uses a 12 MHz kernel. A faster pad transition or a higher
    # kernel clock is required for Fm+ under these filter assumptions.
    edge = 25 if board == "c031" else 120
    model = f"speed_hz=1000000,rise_ns={edge},fall_ns={edge}"
    text = re.sub(r"speed_hz=\d+(, rise_ns=180)?", model, files["hardware.toml"])
    need(model in text, key)
    if method == "irq":
        for name in members:
            irq = CHIPS[board]["instances"][name][-1]
            text = text.replace(f'name="{name}"\n', f'name="{name}"\nirq={irq}\n')
        text = text.replace(model, "event_irq=1," + model)
    path.mkdir(exist_ok=True)
    for name, data in files.items():
        (path / name).write_text(data, "utf8")
    target = path / "hardware.toml"
    negative = 0
    if board == "f407":
        target.write_text(text, "utf8")
        command("validate", path, reject="400 kHz")
        negative = 1
    else:
        files["hardware.toml"] = text
        for bad in ["speed_hz=1000001", "speed_hz=1000000,rise_ns=121", "speed_hz=1000000,fall_ns=121"]:
            target.write_text(text.replace(model, bad, 1), "utf8")
            command("validate", path, reject="I2C")
            negative += 1
    result = build(path, files)
    result.update(controllers=members, speed_limit=1_000_000 if board != "f407" else "control <=400 kHz",
                  negative=negative, edge_ns=edge if board != "f407" else None)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    suite(["g474_irq", "h743_irq", "c031_dma", "g071_dma", "f407_control"], one, args.out, 3)
