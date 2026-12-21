"""Small, fixed bench profiles. The reference masks do not come from the generator."""
from dataclasses import dataclass
from pathlib import Path
import argparse
import re


@dataclass(frozen=True)
class Pll:
    mhz: int
    m: int
    n: int
    div: int
    ahb: int
    apb1: int
    ws: int
    vos: int
    registers: tuple

    @property
    def cpu(self):
        return self.mhz * 1_000_000

    @property
    def counter(self):
        # Only these three frequency pairs are reviewed here.
        return self.cpu // 2

    @property
    def config(self):
        return dict(source="PLL_HSI", pll=dict(m=self.m, n=self.n, div=self.div), ahb_div=self.ahb,
                    apb1_div=self.apb1, apb2_div=2, voltage_scale=self.vos, flash_wait_states=self.ws)

    def check(self, values):
        if values.keys() != {hex(a) for a, _, _ in self.registers}:
            raise ValueError("incomplete PLL register snapshot")
        for a, mask, expected in self.registers:
            value = int(values[hex(a)], 16)
            if value & mask != expected:
                raise ValueError(f"PLL register {a:#x}: {value:#x} & {mask:#x} != {expected:#x}")


PLANS = {
    "STM32F407VET6": Pll(96, 8, 192, 4, 1, 4, 4, 1, (
        (0x40023800, 0x03000003, 0x03000003), (0x40023808, 0xfcff, 0x940a),
        (0x40023804, 0x0f437fff, 0x0a013008), (0x40023c00, 7, 4),
        (0x40007000, 1 << 14, 1 << 14))),
    "STM32G474RCT6": Pll(80, 4, 40, 2, 1, 4, 3, 1, (
        (0x40021000, 0x03000500, 0x03000500), (0x40021008, 0x3fff, 0x250f),
        (0x4002100c, 0x07117ff3, 0x01002832), (0x40022000, 15, 3),
        (0x40007000, 0x600, 0x200), (0x40007014, 0x400, 0), (0x40007080, 0x100, 0x100))),
    "STM32H743ZIT6": Pll(128, 16, 64, 2, 2, 2, 1, 3, (
        (0x58024400, 0x0300001d, 0x03000005), (0x58024410, 0x803f, 0x1b),
        (0x58024418, 0xf7f, 0x48), (0x5802441c, 0x770, 0x440), (0x58024420, 0x70, 0x40),
        (0x58024428, 0x3f3, 0x100), (0x5802442c, 0x7000f, 0x10008), (0x58024430, 0xffff, 0x23f),
        (0x52002000, 0x3f, 0x11), (0x58024818, 0xe000, 0x6000))),
}


def profile(model, image):
    rates = (image or {}).get("clock_tree", {})
    if rates.get("source", "HSI") == "HSI":
        return None
    p = PLANS[model]
    if (rates["source"] != "PLL_HSI" or rates["cpu_hz"] != p.cpu or rates["budget_hz"] != p.counter
            or rates["systick_hz"] != p.cpu or rates["ahb_hz"] != p.cpu // p.ahb):
        raise ValueError("unreviewed clock profile for this fixture")
    return p


def confirmed(result, model):
    if "pll_registers" not in result:
        return None
    p = PLANS[model]
    p.check(result["pll_registers"])
    p.check(result.get("pll_registers_later", {}))
    if not result.get("halted_for_snapshots") or result.get("hsi_field") is not False:
        raise ValueError("unconfirmed PLL source")
    return p


def convert(text, model):
    p = PLANS[model]
    header = re.sub(r"(?m)^cpu_hz = [0-9]+$", f"cpu_hz = {p.cpu}", text)
    header = header.replace('board = "SWD-HSI"', 'board = "SWD-PLL"')
    return header + f"""
[clock]
source = "PLL_HSI"
pll = {{ m = {p.m}, n = {p.n}, div = {p.div} }}
ahb_div = {p.ahb}
apb1_div = {p.apb1}
apb2_div = 2
voltage_scale = {p.vos}
flash_wait_states = {p.ws}
"""


def project(board, case, pll, base):
    import prepare
    dest = prepare.prepare(board, case, base / ("pll" if pll else "hsi"))
    hw = dest / "hardware.toml"
    text = re.sub(r"(?m)^flash_bytes = [0-9]+$", "flash_bytes = 131072", hw.read_text("ascii"))
    if pll:
        text = convert(text, prepare.BOARDS[board][0])
    hw.write_text(text, "ascii", newline="\n")
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Materialize only, no probe access")
    parser.add_argument("board", choices=("f407ve", "g474rc", "h743zi"))
    parser.add_argument("case", choices=("core", "quota", "timer"))
    parser.add_argument("--pll", action="store_true")
    args = parser.parse_args()
    print(project(args.board, args.case, args.pll, Path(__file__).resolve().parents[2] / "target/clock"))
