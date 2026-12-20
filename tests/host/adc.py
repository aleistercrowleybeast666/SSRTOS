"""Offline ADC contracts, synthetic SWD decoder controls and optional target builds."""
import argparse
from pathlib import Path
import tempfile
from unittest.mock import patch

from bench import prepare, rejects, swd
from editor import run


def configuration(board, tmp, matrix):
    project = prepare.prepare(board, "adc", tmp)
    adc, _, channel, timer, _ = prepare.ANALOG[board]
    verified = run("validate", project)
    assert not verified["hardware"]["pins"]
    assert [d["name"] for d in verified["hardware"]["devices"]] == [adc, timer]
    for file, before, after, error in [
        ("hardware", "init=1, vrefint=1", "init=0, vrefint=1", "SS316"),
        ("hardware", "vrefint=1", "vrefint=0", "SS208"),
        ("hardware", "vrefint=1", "vrefint=2", "SS208"),
        ("hardware", "period_us=60000", "period_us=60000, vrefint=1", "SS208"),
        ("system", f"first = {channel}", f"first = {channel - 1}", "SS316"),
        ("system", f"last = {channel}", "last = 255", "SS316"),
        ("system", 'rights = ["read"]', 'rights = ["write"]', "SS316"),
    ]:
        path = project / (file + ".toml")
        original = path.read_bytes()
        assert before.encode() in original
        path.write_bytes(original.replace(before.encode(), after.encode(), 1))
        run("validate", project, error=error)
        path.write_bytes(original)
    if matrix:
        run("build", project)
        check = run("verify", project)
        assert check["image"] == "IMAGE_CONSISTENT" and check["lean_theorems"] > 0
        assert not check["simulation"] and check["verification"]["status"] == "PASS"
        print(f'PASS {board} image and {check["lean_theorems"]} generated theorems')


def decoder(board, tmp):
    model, _, mhz, _, _ = prepare.BOARDS[board]
    adc, _, channel, timer, _ = prepare.ANALOG[board]

    def row(n):
        return [0x53534131, 1, 0, n, 24 * n, 32 * n, 31, n, channel, 1874,
                *range(1484, 1516), n]

    def observe(groups):
        status = {"systick_load": mhz * 1000 - 1}
        with patch.object(swd, "application_symbol", return_value=0x20000080) as address, \
             patch.object(swd, "read_status", return_value=(status, groups)) as read:
            reply = swd.observe("", model, tmp / "app.elf", [], "bench_adc", 1, image={}, out=tmp)
            assert address.call_args.args[3:] == ("reference", "s_bench_report", 172)
            assert read.call_args.args[3] == 43
            return reply

    torn = row(3)
    torn[-1] = 0
    reply = observe([[row(2), row(2), torn], [row(42), row(42)]])
    assert reply["coherent_samples"] == [2, 2]
    assert reply["delta"] == {"rounds": 40, "ticks": 960, "conversions": 1280}
    assert (reply["adc"], reply["endpoint"], reply["timer"]) == (adc, channel, timer)
    assert reply["batches"][0]["mean"] == 1499.5 and not reply["calibrated_voltage"]
    assert reply["batches"][1]["rounds"] == 42 and reply["pins"] == []
    for index, invalid in [(0, 0), (1, 2), (2, 4), (3, 8), (4, 0), (5, 31), (6, 2), (7, 0),
                           (8, channel - 1), (9, 0), (9, 60000), (10, 899), (41, 3201), (42, 0)]:
        bad = row(42)
        bad[index] = invalid
        rejects(lambda: observe([[row(2)] * 2, [bad] * 2]))
    rejects(lambda: observe([[row(2)] * 2, [row(2)] * 2]))
    rejects(lambda: observe([[row(2)] * 2, [row(42)[:-1]] * 2]))
    rejects(lambda: observe([[row(2)] * 2, [row(42), torn]]))


def reference_f103(tmp, matrix):
    project = tmp / "F103Reference"
    run("new", project, "f103_adc")
    hardware = project / "hardware.toml"
    system = project / "system.toml"
    data = run("validate", project)
    assert data["hardware"]["mcu"] == "STM32F103C8T6" and not data["hardware"]["pins"]
    device, = data["hardware"]["devices"]
    assert device["name"] == "ADC1" and device["settings"] == {"init": 1, "vrefint": 1}
    item, = [t for t in run("catalog")["templates"] if t["id"] == "f103_adc"]
    assert item["requires_board"]
    run("test", project, error="SS512")
    for file, before, after, error in [
        (hardware, "irq = 18", "irq = 19", "SS208"),
        (hardware, "vrefint = 1", "vrefint = 0", "SS208"),
        (system, "first = 17", "first = 16", "SS316"),
        (system, "last = 17", "last = 18", "SS316"),
        (system, 'rights = ["read"]', 'rights = ["write"]', "SS316")
    ]:
        original = file.read_bytes()
        assert before.encode() in original
        file.write_bytes(original.replace(before.encode(), after.encode(), 1))
        run("validate", project, error=error)
        file.write_bytes(original)
    if matrix:
        result = run("build", project)
        checked = run("verify", project)
        assert result["flash_programmed"] < 65536 and result["ram_reserved"] < 20480
        assert checked["image"] == "IMAGE_CONSISTENT" and checked["lean_theorems"] > 0
        assert checked["verification"]["status"] == "PASS" and run("flash", project)["dry_run"]
    print("PASS F103 internal ADC, 5 invalid plans, hardware-only execution gate")


def mixed_channels(tmp):
    # A single typed handle can address two disjoint grants. Compilation only.
    project = prepare.prepare("g474rc", "adc", tmp / "split")
    hw = project / "hardware.toml"
    hw.write_text(hw.read_text().replace('name = "ADC1"', 'name = "ADC1"\npins = ["PA0"]') +
                  '\n[pins]\nPA0 = "ADC1_IN1"\n', encoding="utf-8")
    sys = project / "system.toml"
    sys.write_text(sys.read_text().replace('"adc.c"', '"both.rs"').replace("permissions = [",
                   'permissions = [\n    {device="ADC1", rights=["read"], first=1, last=1},'),
                   encoding="utf-8")
    (project / "both.rs").write_text('''#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Reference_Run() -> ! {
    loop {
        let _ = HANDLE_ADC1.adc(1);
        let _ = HANDLE_ADC1.adc(18);
        let _ = ss::sleep(20);
    }
}
''', encoding="utf-8")
    run("validate", project)
    run("build", project)
    result = run("verify", project)
    assert result["image"] == "IMAGE_CONSISTENT"
    generated = project / ".ss/build/app_0"
    assert (generated / "ss_config.h").read_text().count("#define SS_DEVICE_ADC1 ") == 1
    bindings = (generated / "config.rs").read_text()
    assert bindings.count("pub const HANDLE_ADC1:") == bindings.count("pub const DEVICE_ADC1:") == 1
    print("PASS G474 Rust build with two distinct grants and one ADC handle")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-analog-") as tmp:
        reference_f103(Path(tmp), args.matrix)
        for part in prepare.ANALOG:
            decoder(part, Path(tmp))
            configuration(part, Path(tmp), args.matrix)
        if args.matrix:
            mixed_channels(Path(tmp))
    print("PASS 3 M4/M7 ADC profiles and 72 negative controls, offline only")
