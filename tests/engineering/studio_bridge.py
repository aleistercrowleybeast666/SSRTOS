"""Check the desktop and VS Code form transport against the public commands."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/vscode"))
import sdk_docs


def test(cli, db=False):
    count = 0
    def call(*args, data=None, fail=None):
        nonlocal count
        item = subprocess.run([cli, *args, "--json"], cwd=ROOT,
                              input=json.dumps(data or {}).encode(),
                              env={**os.environ, "SSRTOS_SDK": str(ROOT)},
                              capture_output=True, timeout=90)
        response = json.loads(item.stdout)
        count += 1
        if fail:
            assert item.returncode and response["code"] == fail, response
            return
        assert item.returncode == 0 and response["ok"], response
        return response["data"]

    mcu = "STM32F407VET6"
    config = {"mcu": mcu}
    chip = call("studio", "assess-chip", data=config)
    assert chip == call("assess", "--mcu", mcu) and chip["protected"]["adapter"]
    tools = call("studio", "tools", data=config)
    assert tools == call("toolchain", "list", "--mcu", mcu)
    assert call("studio", "install", data={"component": "lean"}) == call("toolchain", "install", "lean")
    assert call("studio", "sdk-list") == call("sdk", "list")
    request = {"source": "PLL_HSI", "cpu_hz": 168000000, "options": {"vdd_min_mv": 3000}}
    chosen = call("studio", "solve", data={**config, "clock": request})
    assert chosen == call("clock", "solve", "--mcu", mcu, "--stdin", data=request)
    assert chosen == call("studio", "check", data={**config, "clock": chosen["clock"]})
    fixture = ROOT / "tests/host/fixtures/reference.ioc"
    options = {"enable": "USART2"}
    imported = call("studio", "assess-ioc", "--ioc", fixture, data=options)
    assert imported == call("assess", fixture, "--enable", "USART2")
    assert imported["protected"]["starter"]["status"] == "PASS"
    assert imported["protected_evidence"]["status"] == "UNKNOWN"
    with tempfile.TemporaryDirectory(prefix="工程 迁移-") as folder:
        parent = Path(folder)
        args = ["studio", "create", "--ioc", fixture, "--parent", parent]
        spec = {**options, "template": "protected_app", "name": "Control", "shared": True}
        plan = call(*args, data=spec)
        project = parent / spec["name"]
        assert not project.exists()
        approved = {**spec, "review": plan["review"]}
        call(*args, "--apply", data={**approved, "name": "Different"}, fail="SS617")
        call(*args, "--apply", data={**approved, "shared": False}, fail="SS617")
        call(*args, "--apply", data=spec, fail="SS652")
        call(*args, "--apply", data={**approved, "name": "../x"}, fail="SS652")
        assert not project.exists()
        created = call(*args, "--apply", data=approved)
        assert Path(created["project"]) == project and created["created"]
        assert (project / "cubemx/board.ioc").read_bytes() == fixture.read_bytes()
        current = call("studio", "assess-project", "--project", project)
        assert current == call("assess", project)
        assert current["protected"]["configuration"] == "PASS" and current["physical"]["status"] == "UNKNOWN"
        assert call("studio", "sdk-status", "--project", project) == call("sdk", "status", project)
        for op, body in (("flash", {}), ("vendor", {}), ("install", {"extra": True}),
                         ("assess-chip", {"project": "outside"}), ("tools", {"name": "safe"})):
            call("studio", op, "--apply", data=body, fail="SS652")

    refs = sdk_docs.index()
    for method, device in (("spi_exchange_start", "SPI5"), ("uart_dma_start", "UART8"),
                           ("can_submit_try", "FDCAN1"), ("timer_capture_try", "TIM4"),
                           ("adc_scan_start", "ADC5"), ("i2c_recover_start", "I2C4")):
        assert device in refs["ss::driver::Device::" + method]["devices"]
    result = {"scope": "host commands; no live board actions", "schema": 1, "status": "PASS",
              "cli": hashlib.sha256(cli.read_bytes()).hexdigest(), "c_entries": len(sdk_docs.c_api()),
              "entries": len(refs), "ioc_protected_configuration": "PASS", "physical": "UNKNOWN"}
    if db:
        query = call("studio", "chip-list", data={"filter": "STM32F407V"})
        assert query == call("stm32", "list", "--filter", "STM32F407V")
        assert call("studio", "chip-inspect", data=config) == call("stm32", "inspect", "--mcu", mcu)
        result["database_parts"] = query["count"]
    result["cli_calls"] = count
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cli", type=Path, default=ROOT / "target/debug/ss.exe")
    p.add_argument("--db", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.out and args.out.exists():
        p.error("choose a new result file")
    result = test(args.cli.resolve(strict=True), args.db)
    print(json.dumps(result))
    if args.out:
        args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf8", newline="\n")
