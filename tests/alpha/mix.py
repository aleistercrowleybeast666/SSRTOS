"""Dedicated mixed CPU, IPC, pool, log and recovery workload. No probe access."""
from pathlib import Path
import shutil
import alpha_support as c
from alpha_support import require
import clock_bench


def profile(board):
    return clock_bench.PLANS[c.prepare.BOARDS[board][0]]

MIX = c.HERE / "mix"


def make(folder, board, diagnostic=False, pll=True):
    require(board in c.BOARDS, "board")
    mcu, n, mhz, _, ram = c.prepare.BOARDS[board]
    shutil.copytree(MIX, folder)
    text = f'''version = 1
mcu = "{mcu}"
package = "LQFP{n}"
board = "SWD-HSI"
cpu_hz = {mhz * 1000000}
flash_bytes = 131072
ram_bytes = {(ram - 16 if diagnostic else ram) * 1024}
'''
    if diagnostic and pll:
        text = clock_bench.convert(text, mcu)
    (folder / "hardware.toml").write_text(text, "ascii", newline="\n")
