"""Physical deadline vector, ownership and explicit simulation scope. No probe."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from editor import ROOT, run

sys.path.insert(0, str(ROOT / "tests/hardware"))
import prepare


def reservations(root):
    for board in ("f407ve", "g474rc", "h743zi"):
        project = prepare.prepare(board, "timing", root)
        run("validate", project)
        h = project / "hardware.toml"
        s = project / "system.toml"
        hardware = h.read_text(encoding="utf-8")
        for item in ('name="TIM5"', 'name="TIM2"\nirq=50'):
            h.write_text(hardware + "\n[[devices]]\n" + item + "\n", encoding="utf-8")
            run("validate", project, error="SS205")
        h.write_text(hardware, encoding="utf-8")
        source = s.read_text(encoding="utf-8")
        s.write_text(source.replace("[kernel]", "[kernel]\ntickless=true"), encoding="utf-8")
        run("validate", project, error="SS407")
    print("PASS TIM5, IRQ 50, tickless rejected on three Protected targets")


def images(project):
    tool = Path(os.environ.get("SSRTOS_VERIFY", ROOT / "target/debug/ss-verify"))
    for where in ("build", "simulation"):
        folder = project / ".ss" / where
        data = json.loads((folder / "image.json").read_bytes())
        timer = data["time_enforcement"]
        assert timer["proven_stop_bound"] is None and data["mode"] == "Protected"
        if where == "simulation":
            assert timer == dict(source="SysTick", billing="tick sampling", hardware_status="N/A",
                                 forced_compare_vector=False, proven_stop_bound=None)
            continue
        assert timer == dict(source="TIM5_CH1", billing="dispatch intervals", irq=50,
                             unit_counts=32000, hardware_status="UNKNOWN",
                             forced_compare_vector=True, proven_stop_bound=None)
        elf = folder / "firmware.elf"
        saved = elf.read_bytes()
        # Linker puts vectors at the start of the binary. Find that exact,
        # unique string in the ELF. Only edit the disposable local copy.
        vectors = (folder / "firmware.bin").read_bytes()[:(16 + data["interrupts"]) * 4]
        assert saved.count(vectors) == 1
        target = 4 * (16 + 50)
        assert vectors[target:target+4] != vectors[target+4:target+8]
        altered = bytearray(saved)
        i = saved.index(vectors) + target
        altered[i:i+4] = saved[i+4:i+8]
        try:
            elf.write_bytes(altered)
            proc = subprocess.run([tool, project, where], capture_output=True, timeout=30)
            assert proc.returncode and b"unexpected interrupt vector" in proc.stderr + proc.stdout
        finally:
            elf.write_bytes(saved)
        subprocess.run([tool, project, where], check=True, timeout=30, stdout=subprocess.DEVNULL)
    print("PASS hardware compare vector substitution rejected, simulator remains sampled")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--elf", action="store_true", help="also build a pair of fresh firmware images")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="budget-timer-") as directory:
        base = Path(directory).resolve()
        reservations(base)
        if args.elf:
            case = prepare.prepare("f407ve", "lifecycle", base)
            run("build", case)
            run("test", case)
            images(case)
