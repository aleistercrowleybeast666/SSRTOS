"""QEMU executes the exported function from entry.S. No STM32 or timing claims."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/host/fixtures"
LINK = """ENTRY(Test_Run)
SECTIONS {
  . = FLASH_BASE;
  .text : { KEEP(*(.test_boot)) *(.text*) *(.rodata*) }
  /DISCARD/ : { *(.vectors) *(.ARM.exidx*) }
}
"""


def test(path, cpu, machine, base, source, expected):
    (path / "link.ld").write_text(LINK.replace("FLASH_BASE", hex(base)), encoding="ascii")
    (path / "entry.S").write_text(source, encoding="utf8")
    subprocess.run(["arm-none-eabi-gcc", "-mthumb", "-mcpu=" + cpu, "-O0", "-fno-lto",
                    "-ffreestanding", "-fno-builtin", "-nostdlib", "-Werror", "-Wall", "-Wextra",
                    "-DSS_IRQ_COUNT=150", "-DSS_MPU", "-Wl,--gc-sections", "-Tlink.ld",
                    FIXTURES / "fill.c", FIXTURES / "fill.S", "entry.S", "-o", "fill.elf"],
                   cwd=path, check=True, timeout=30)
    reply = subprocess.run(["qemu-system-arm", "-M", machine, "-nographic", "-monitor", "none",
                            "-serial", "none", "-semihosting-config", "enable=on,target=native",
                            "-kernel", "fill.elf"], cwd=path, timeout=15, capture_output=True)
    if reply.returncode != expected:
        raise ValueError((machine, reply.returncode, expected, reply.stderr[-500:]))


def main():
    source = (ROOT / "arch/arm/entry.S").read_text(encoding="utf8")
    bad = [
        ("    stmia r0!, {r2-r5}\n", "", 2),
        ("    pop {r4,r5}", "    str r2, [r0]\n    pop {r4,r5}", 2),
        ("    pop {r4,r5}", "    pop {r4,r5}\n    movs r5, #0", 1),
        (".Lfill_return:\n", ".Lfill_return:\n    cpsie i\n", 1),
    ]
    with tempfile.TemporaryDirectory(prefix="ss-fill-") as tmp:
        for target in [("cortex-m4", "netduinoplus2", 0x08000000), ("cortex-m7", "mps2-an500", 0)]:
            test(Path(tmp), *target, source, 0)
            start = source.index("ss_arch_fill_blocks:")
            for old, new, status in bad:
                if old not in source[start:]:
                    raise ValueError("missing mutation " + old)
                mutant = source[:start] + source[start:].replace(old, new, 1)
                test(Path(tmp), *target, mutant, status)
            print("PASS", target[0], "90 fill cases and", len(bad), "negative controls")


if __name__ == "__main__":
    main()
