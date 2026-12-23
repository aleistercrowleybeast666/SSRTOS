"""Build one-bit controls and opt-in four-bit SDIO and SDMMC. No board access."""
import argparse
import subprocess
from pathlib import Path

from arm_fixture import build, command, need, suite
from card_build import files_for


def one(path, key):
    case, width = key.rsplit("_", 1)
    files = files_for(case)
    tests = []
    if width == "4":
        ctrl = "SDMMC1" if key.startswith("h743") else "SDIO"
        pads = "".join(f'PC{8+i} = "{ctrl}_D{i}"\n' for i in range(1, 4))
        hw = files["hardware.toml"].replace("[pins]\n", "[pins]\n" + pads)
        hw = hw.replace('"PC8", "PC12"', '"PC8", "PC9", "PC10", "PC11", "PC12"')
        hw = hw.replace("read_blocks = 1", "read_blocks = 1, bus_width = 4")
        files["hardware.toml"] = hw
        if case in ("f407_pio", "h743_dma"):
            tests = [("bus_width = 4", "bus_width = 8", "bus_width"),
                     ("bus_width = 4", "bus_width = 1", "pin set"),
                     ('"PC10", ', '', 'pin set')]
            path.mkdir()
            for name, data in files.items():
                (path / name).write_text(data, "utf8")
            for before, after, why in tests:
                need(before in hw, before)
                (path / "hardware.toml").write_text(hw.replace(before, after, 1), "utf8")
                command("validate", path, reject=why)
    result = build(path, files, ("DEVICES", [9], "device table mismatch"), record=bool(tests))
    nm = subprocess.check_output(["arm-none-eabi-nm", "-C", path / ".ss/build/firmware.elf"], text=True)
    negotiation = any("::sd::wide::" in line and "::negotiate" in line for line in nm.splitlines())
    need(negotiation == (width == "4"), (key, "unexpected SD negotiation linkage"))
    need("::sd::" in nm, "no SD implementation in ELF")
    result["negotiation_linked"] = negotiation
    result["width"] = int(width)
    result["negative"] = len(tests)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    suite(["h743_dma_4", "f407_pio_4", "h743_pio_4", "h743_rust_4",
           "f407_one_4", "f407_one_1", "h743_rust_1"], one, args.out, 3)
