"""Materialize a two-file test project. Never connects to a probe."""
import argparse
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).resolve().parent / "stand"
BOARDS = {
    "f407ve": ("STM32F407VET6", 100, 16, 512, 128),
    "f407ze": ("STM32F407ZET6", 144, 16, 512, 128),
    "f407vg": ("STM32F407VGT6", 100, 16, 1024, 128),
    "h743zi": ("STM32H743ZIT6", 144, 64, 2048, 512),
    "g474rc": ("STM32G474RCT6", 64, 16, 256, 96),
    "g474re": ("STM32G474RET6", 64, 16, 512, 96),
    "f103c8": ("STM32F103C8T6", 48, 8, 64, 20),
}


def prepare(board, case, base):
    mcu, pins, mhz, flash, ram = BOARDS[board]
    if case == "qspi" and board != "h743zi":
        raise ValueError("QUADSPI stand requires the LXB743ZI-P1 pad plan")
    if case == "oled" and not board.startswith("f407"):
        raise ValueError("OLED stand requires the F407 PB10/PB11 profile")
    files = [f"{case}.c"]
    if case == "benchmark":
        if board == "f103c8":
            raise ValueError("cycle tracing requires an M4 or M7 profile")
        # Use one common flash layout, including the first bank on G474RC.
        flash = 128
        files = ["exercise.c", "responder.c", "observer.c", "limiter.c"]
    dest = base / f"{board}-{case}"
    marker = dest / ".bench-generated"
    if dest.exists() and (not marker.is_file() or marker.read_text() != "SSRTOS stand v1"):
        raise SystemExit(f"Unmanaged output directory {dest}")
    if dest.resolve() != dest.absolute():
        raise SystemExit("Redirected stand output directory")
    dest.mkdir(parents=True, exist_ok=True)
    for name in [".bench-generated", "hardware.toml", "system.toml", *files]:
        if (dest / name).resolve() != (dest / name).absolute():
            raise SystemExit("Redirected stand output file")
    marker.write_text("SSRTOS stand v1", encoding="ascii")
    (dest / "hardware.toml").write_text(f"""version = 1
mcu = "{mcu}"
package = "LQFP{pins}"
board = "SWD-HSI"
cpu_hz = {mhz * 1000000}
flash_bytes = {flash * 1024}
ram_bytes = {ram * 1024}
""", encoding="ascii", newline="\n")
    if case == "benchmark":
        source = ROOT / "examples" / case
        system = (source / "system.toml").read_text(encoding="utf-8")
        (dest / "system.toml").write_text(system.replace("flash_bytes = 32768", "flash_bytes = 8192"),
                                           encoding="utf-8", newline="\n")
        for name in files:
            shutil.copyfile(source / name, dest / name)
        return dest
    extra = SOURCE / f"{case}.hw.toml"
    if extra.is_file():
        with (dest / "hardware.toml").open("a", encoding="ascii", newline="\n") as output:
            output.write(extra.read_text(encoding="ascii"))
    shutil.copyfile(SOURCE / f"{case}.toml", dest / "system.toml")
    shutil.copyfile(SOURCE / f"{case}.c", dest / f"{case}.c")
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", choices=BOARDS)
    parser.add_argument("case", choices=["boot", "core", "oled", "qspi", "benchmark"])
    args = parser.parse_args()
    print(prepare(args.board, args.case, ROOT / "target/boards"))
