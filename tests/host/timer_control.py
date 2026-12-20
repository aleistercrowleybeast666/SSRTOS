"""Pinless PWM contracts, permission gates, trimming and coherent SWD snapshots."""
import argparse
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

from bench import prepare, rejects, swd
from device_grants import board as route, grant, project as declaration
from editor import run

SYMBOLS = {"ss_driver_timer_" + name for name in ("configure", "run", "reset", "query")}


def configuration(board, tmp):
    path = prepare.prepare(board, "timer", tmp)
    timer, irq = prepare.ANALOG[board][-2:]
    pad = "PA0" if timer == "TIM2" else "PA8"
    model = run("validate", path)
    d, = model["hardware"]["devices"]
    assert not model["hardware"]["pins"] and not d["pins"] and d["name"] == timer and d["irq"] == irq
    assert d["settings"] == {"init": 1, "internal_pwm": 1, "period_us": 60000}
    a, b = model["system"]["apps"]
    assert len(a["permissions"]) == 2 and not b["permissions"]
    bad = [
        ("hardware", "internal_pwm=1", "internal_pwm=0", "SS316"),
        ("hardware", "internal_pwm=1", "internal_pwm=2", "SS208"),
        ("hardware", "init=1", "init=0", "SS208"),
        ("hardware", "period_us=60000", "period_us=65536", "SS208"),
        ("hardware", "period_us=60000", "period_us=1", "SS208"),
        ("hardware", "[[devices]]", f'[pins]\n{pad}="{timer}_CH1"\n[[devices]]\npins=["{pad}"]', "SS208"),
        ("system", "exclusive = true", "exclusive = false", "SS316"),
        ("system", "first = 1, last = 1", "first = 0, last = 1", "SS316"),
        ("system", 'name = "peer"', f'name = "peer"\npermissions=[{{device="{timer}", rights=["read"]}}]', "SS316"),
    ]
    for file, before, after, error in bad:
        edit = path / (file + ".toml")
        raw = edit.read_bytes()
        assert before.encode() in raw
        edit.write_bytes(raw.replace(before.encode(), after.encode(), 1))
        run("validate", path, error=error)
        edit.write_bytes(raw)
    print(f"PASS {board} no pins, invalid settings, timer limits, disjoint owner and peer denial")
    return path


def decoder(board, tmp):
    model, _, mhz, _, _ = prepare.BOARDS[board]
    timer, _ = prepare.ANALOG[board][-2:]

    def row(n):
        period = 1000 + 250 * (n % 4)
        return [0x53535431, 1, 0, n, 10*n, n*2, 127, n, period, period * (1 + n % 7) // 8,
                period - 1, 1, 1, n]

    def read(groups):
        with patch.object(swd, "application_symbol", return_value=0x20000400) as address, \
             patch.object(swd, "read_status", return_value=({"systick_load":mhz * 1000 - 1}, groups)) as capture:
            result = swd.observe("", model, tmp / "app.elf", [], "bench_timer", 1, image={}, out=tmp)
            assert address.call_args.args[3:] == ("clocked", "s_bench_report", 56)
            assert capture.call_args.args[3] == 14
            return result

    torn = row(99)
    torn[-1] = 0
    result = read([[row(2), torn, row(3)], [row(102), row(103), torn]])
    assert result["delta"] == dict(rounds=100, ticks=1000, peer_sequence=200)
    assert result["timer"] == timer and result["peer_checks_per_publication"] == 6
    assert not result["routed_pads"] and not result["external_waveform_measured"]
    assert result["batches"][0]["rounds"] == 3 and result["batches"][1]["rounds"] == 103
    for index, damage in enumerate([0, 0, 1, 2, 30, 6, 0, 2, 0, 0, 1750, 0, 0, 2]):
        bad = row(103)
        bad[index] = damage
        rejects(lambda: read([[row(3)]*2, [bad]*2]))
    rejects(lambda: read([[row(3)]*2, [row(103)[:-1]]*2]))
    rejects(lambda: read([[row(3)]*2, [torn, row(103)]]))
    rejects(lambda: read([[row(3)]*2, [row(3)]*2]))


def image(path, active):
    report = run("build", path)
    verify = run("verify", path)
    assert report["image"] == verify["image"] == "IMAGE_CONSISTENT"
    assert verify["verification"]["status"] == "PASS" and verify["verification"]["scope"] == "artifact"
    model = run("report", path)["lean"]
    assert model["facts"]["Endpoints"] and model["theorems"] == verify["lean_theorems"]
    text = subprocess.check_output(["arm-none-eabi-nm", path / ".ss/build/firmware.elf"], text=True)
    present = {line.split()[-1] for line in text.splitlines() if line.strip()}
    assert present & SYMBOLS == (SYMBOLS if active else set())
    assert "ss_driver_timer_read" in present and "ss_driver_pwm_write" in present
    print(f'PASS {path.name} timer controls={active}, {report["flash_programmed"]} B Flash, '
          f'{report["ram_reserved"]} B RAM, {model["theorems"]} theorems', flush=True)
    return report


def compare(tmp):
    # Same input source and grants, only the new feature is toggled. F103
    # deliberately receives no physical control commands.
    path = tmp / "f103-timer"
    pins = route("f103", "TIM2").replace('pins=["PA0"]', "pins=[]").replace('PA0="TIM2_CH1"', "")
    rows = [grant("TIM2", "configure manage reset read", exclusive=True)]
    declaration(path, pins, rows)
    off = image(path, False)
    declaration(path, pins.replace("init=1", "init=1,internal_pwm=1"), rows)
    on = image(path, True)
    assert off["flash_programmed"] < on["flash_programmed"] and off["ram_reserved"] == on["ram_reserved"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-timer-") as out:
        folder = Path(out)
        for part in prepare.ANALOG:
            decoder(part, folder)
            project = configuration(part, folder)
            if args.matrix:
                image(project, True)
        print("PASS 3 internal timers, 27 configuration and 51 synthetic snapshot rejections")
        if args.matrix:
            compare(folder)
