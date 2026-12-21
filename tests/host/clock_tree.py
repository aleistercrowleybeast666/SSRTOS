"""CLI clock agreement and independent ELF checks, never opens a probe."""
import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from editor import ROOT, run
sys.path.insert(0, str(ROOT / "tests/hardware"))
import clock_bench as cb
import prepare


def selection(base):
    indexed = {p["chip"]["mcu"]: p for p in run("platform")["targets"]}
    for board in ("f407ve", "g474rc", "h743zi"):
        model = prepare.BOARDS[board][0]
        desc = run("platform", "--mcu", model)
        assert desc == indexed[model] and desc["reference_target"]
        assert desc["budget_timer"] == dict(bus="APB1", channel=1, bits=32, instance="TIM5", irq=50)
        assert desc["protection_available"] and desc["host_plugin_runs_on_device"] is False
        assert desc["peripherals"] and desc["board_evidence"] == "UNKNOWN"
        d = cb.project(board, "quota", True, base)
        data = run("platform", d)
        pll = cb.PLANS[model]
        assert cb.profile(model, {"clock_tree": data["clocks"]}) == pll
        editor = run("editor", d)
        assert editor["rates"] == data["clocks"]
        expected = dict(pll.config, bypass=False)
        assert desc["family"]["preset"] == dict(cpu_hz=pll.cpu, clock=expected)
        assert editor["model"]["hardware"]["clock"] == expected
        hw = d / "hardware.toml"
        plan = hw.read_text("ascii")
        for a, b, code in [
            ("apb1_div = " + str(pll.apb1), "apb1_div = 0", "SS221"),
            ("cpu_hz = " + str(pll.cpu), "cpu_hz = 16000000", "SS203"),
            ("flash_wait_states = " + str(pll.ws), "flash_wait_states = 0", "SS221"),
            ("[clock]", 'platform = "custom"\n[clock]', "SS220"),
            ("[clock]", '[[devices]]\nname = "TIM5"\n[clock]', "SS205"),
            ("source =", "raw_register = 0\nsource =", "SS101"),
        ]:
            assert a in plan
            hw.write_text(plan.replace(a, b), "ascii")
            run("validate", d, error=code)
        hw.write_text(plan, "ascii")
        run("test", d, error="SS512")
        for a, mask, _ in pll.registers:
            regs = {hex(addr): hex(v) for addr, _, v in pll.registers}
            pll.check(regs)
            regs[hex(a)] = hex(int(regs[hex(a)], 16) ^ (mask & -mask))
            try:
                pll.check(regs)
            except ValueError:
                continue
            raise AssertionError("independent register mismatch accepted")
        reset = cb.project(board, "quota", False, base)
        assert run("platform", reset)["initialization"] == {"steps": [], "checks": []}
    assert not indexed["STM32F103C8T6"]["protection_available"]
    assert not indexed["STM32F407ZET6"]["reference_target"]
    run("platform", "--mcu", "UNKNOWN", error="SS220")
    print("PASS STM32 platform registry, three nominal PLL trees, power and clock rejection")


def elf(base):
    verify = Path(os.environ.get("SSRTOS_VERIFY", ROOT / "target/debug/ss-verify"))
    d = cb.project("g474rc", "core", True, base)
    data = run("platform", d)
    run("build", d)
    out = d / ".ss/build"
    image = json.loads((out / "image.json").read_bytes())
    assert image["clock_tree"] == data["clocks"]
    path = out / "firmware.elf"
    raw = path.read_bytes()
    for key in ("steps", "checks"):
        block = b"".join(struct.pack("<I", v) for row in data["initialization"][key] for v in row)
        assert raw.count(block) == 1
        bad = bytearray(raw)
        bad[raw.index(block) + len(block) - 4] ^= 1
        try:
            path.write_bytes(bad)
            check = subprocess.run([verify, d, "build"], capture_output=True, timeout=30)
            assert check.returncode and b"clock table differs" in check.stderr + check.stdout
        finally:
            path.write_bytes(raw)
    run("verify", d)
    print("PASS modified startup and readback tables rejected, pristine ELF reverified")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--elf", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="ss-clock-") as path:
        selection(Path(path).resolve())
        if args.elf:
            elf(Path(path).resolve())
