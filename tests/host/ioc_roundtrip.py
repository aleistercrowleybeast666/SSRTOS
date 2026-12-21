"""Development path through the CLI. No board access, no CubeMX installation."""
import argparse
from pathlib import Path
import sys
import tempfile
import tomllib
from editor import ROOT, IOC, run
sys.path.insert(0, str(ROOT / "tests/hardware"))
import clock_bench as cb
import prepare


def read(path):
    return tomllib.loads(path.read_text(encoding="utf8"))


def clocks(base):
    for board in ("g474rc", "f407ve", "h743zi"):
        part = prepare.BOARDS[board][0]
        plan = cb.PLANS[part]
        d = base / board
        run("new", d, "minimal", "--mcu", part)
        src = base / (board + ".ioc")
        output = "R" if board.startswith("g4") else "P"
        raw = f"""Mcu.CPN={part}
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_PLLCLK
RCC.PLLSourceVirtual=RCC_PLLSOURCE_HSI
RCC.PLLM=RCC_PLLM_DIV{plan.m}
RCC.PLLN={plan.n}
RCC.PLL{output}=RCC_PLL{output}_DIV{plan.div}
RCC.AHBCLKDivider=RCC_SYSCLK_DIV{plan.ahb}
RCC.APB1CLKDivider=RCC_HCLK_DIV{plan.apb1}
RCC.APB2CLKDivider=RCC_HCLK_DIV2
RCC.CortexFreq_Value={plan.cpu}
RCC.HCLKFreq_Value={plan.cpu // plan.ahb}
RCC.APB1TimFreq_Value={plan.counter}
RCC.UnreviewedMux=USB
"""
        src.write_text(raw, encoding="utf8")
        preview = run("import-ioc", src, d)
        assert preview["can_apply"] and preview["review_required"] and preview["clock_review"]["status"] == "derived"
        assert any(note["key"] == "RCC.UnreviewedMux" for note in preview["unknown"])
        assert preview["hardware"]["clock"]["pll"] == plan.config["pll"]
        run("import-ioc", src, d, "--apply", error="SS617")
        run("import-ioc", src, d, "--apply", "--review", preview["review"])
        assert run("platform", d)["clocks"]["budget_hz"] == plan.counter
        assert run("port", "inspect", d)["capabilities"]["budget_timer"]["clock_hz"] == plan.counter
        src.write_text(raw + "RCC.APB1Freq_Value=3000000\n", encoding="utf8")
        bad = run("import-ioc", src, d)
        assert bad["clock_review"]["status"] == "unsupported" and not bad["can_apply"]
        run("import-ioc", src, d, "--apply", error="SS614")
        keep = run("import-ioc", src, d, "--keep-clock")
        assert keep["can_apply"] and keep["hardware"]["cpu_hz"] == plan.cpu
        src.write_text(raw.replace("PLLCLK", "HSE"), encoding="utf8")
        assert not run("import-ioc", src, d)["can_apply"]
    print("PASS three PLL imports, explicit confirmation, invalid frequency and oscillator wiring")


def merge(base):
    d = base / "lab"
    run("new", d, "minimal", "--mcu", "STM32F407VGT6")
    h, s = d / "hardware.toml", d / "system.toml"
    h.write_text("# local board comment\n" + h.read_text(encoding="utf8"), encoding="utf8")
    system = s.read_bytes()
    src = base / "overlay.ioc"
    original = IOC.read_text(encoding="utf8")
    src.write_text(original, "utf8")
    first = run("import-ioc", src, d, "--enable", "USART2", "--apply")
    assert first["applied"] and first["clock_review"]["status"] == "incomplete"
    assert "# local board comment" in h.read_text("utf8")
    assert not run("import-ioc", src, d)["changes"]
    with h.open("a", encoding="utf8") as handle:
        handle.write('\n[bindings]\nconsole = "USART2"\n')
    local = h.read_text("utf8").replace("115200", "57600")
    h.write_text(local, "utf8")
    before = h.read_bytes()
    incoming = original.replace("115200", "38400").replace("console", "uart0")
    src.write_text(incoming, "utf8")
    a = run("import-ioc", src, d)
    assert a["has_baseline"] and not a["can_apply"] and any(
        x["field"] == "devices.USART2.settings.baud" and x["base"] == 115200
        and x["current"] == 57600 and x["incoming"] == 38400 for x in a["changes"])
    run("import-ioc", src, d, "--apply", error="SS614")
    assert h.read_bytes() == before
    take = run("import-ioc", src, d, "--prefer", "ioc")
    assert take["can_apply"] and "38400" in take["hardware_toml"]
    b = run("import-ioc", src, d, "--prefer", "local")
    run("import-ioc", src, d, "--prefer", "ioc", "--apply", "--review", b["review"], error="SS617")
    src.write_text(incoming + "\n# changed\n", "utf8")
    run("import-ioc", src, d, "--prefer", "local", "--apply", "--review", b["review"], error="SS617")
    src.write_text(incoming, "utf8")
    run("import-ioc", src, d, "--prefer", "local", "--apply", "--review", b["review"])
    now = read(h)
    assert now["bindings"]["console"] == "USART2" and now["external"]["label.PA2"] == "uart0"
    dev = next(d for d in now["devices"] if d["name"] == "USART2")
    assert dev["settings"]["baud"] == 57600 and dev["settings"]["init"] == 1 and dev["dma"]
    assert s.read_bytes() == system
    again = run("import-ioc", src, d)
    assert again["can_apply"] and not again["review_required"]
    assert "57600" in again["hardware_toml"]
    snap = d / ".ss/ioc" / (now["external"]["ioc.baseline"] + ".json")
    snap.write_bytes(snap.read_bytes() + b"\n")
    run("import-ioc", src, d, error="SS616")
    snap.unlink()
    assert not run("import-ioc", src, d)["can_apply"]
    print("PASS merge, IO ownership, stale review, manual baud, local binding and absent/corrupt base")


def bindings(base, build):
    d = prepare.prepare("f407ve", "timer", base)
    hw = d / "hardware.toml"
    sysfile = d / "system.toml"
    h = hw.read_text("utf8") + '\n[bindings]\nclock_out="TIM2"\n'
    s = sysfile.read_text("utf8").replace('device = "TIM2"', 'device = "clock_out"')
    sysfile.write_text(s, "utf8")
    for bad in ('Clock_Out="TIM2"', 'SysTick="TIM2"', 'TIM1="TIM2"', 'alias="clock_out"'):
        hw.write_text(h + bad + "\n", "utf8")
        run("validate", d, error="SS222")
    hw.write_text(h + 'other="TIM2"\n', "utf8")
    for name in ("other", "TIM2"):
        add = f'permissions = [{{device="{name}", rights=["read"], exclusive=true}}]\n'
        sysfile.write_text(s.replace('name = "peer"\n','name = "peer"\n'+add), "utf8")
        run("validate", d, error="SS316")
    sysfile.write_text(s, "utf8")
    (d / "stand_plan.h").write_text("#ifndef __STAND_PLAN_H\n#define __STAND_PLAN_H\n"
                                    "#define STAND_TIMER SS_DEVICE_CLOCK_OUT\n#endif\n", "ascii")
    run("validate", d)
    if build:
        run("build", d)
        assert run("verify", d)["verification"]["status"] == "PASS"
    print("PASS alias names, physical exclusivity and binding " + ("ELF" if build else "validation"))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true")
    with tempfile.TemporaryDirectory(prefix="ss-ioc-") as folder:
        root = Path(folder).resolve()
        clocks(root)
        merge(root)
        bindings(root, parser.parse_args().build)
