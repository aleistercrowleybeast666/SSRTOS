"""Check the generated port contract and review scope. No board access."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from editor import ROOT, run


# Expected values are independent of the CLI catalog.
PARTS = {
    "STM32F407VET6": (16, True),
    "STM32G474RCT6": (16, True),
    "STM32H743ZIT6": (64, True),
    "STM32F103C8T6": (8, False),
}
BASE = {"context_switch", "irq_mask", "fault_entry", "atomic_kernel_updates",
        "memory_barriers", "tick_source"}
ISOLATED = {"mpu", "unprivileged_return", "fault_recovery", "counter", "budget_compare"}
OPTIONAL = {"dma_cache_sync", "cache", "dma_mapping"}


def load(path):
    return json.loads(path.read_bytes())


def scaffold(folder, cross):
    executable = folder / ("template.exe" if os.name == "nt" else "template")
    rustc = ["rustc", "--edition=2021", "-Dwarnings", "minimal.rs"]
    subprocess.run([*rustc, "--test", "-o", executable], cwd=folder, check=True)
    subprocess.run([executable], cwd=folder, check=True)
    if cross:
        for target in ("thumbv7m-none-eabi", "thumbv7em-none-eabihf"):
            subprocess.run([*rustc, "--target", target, "--crate-type=lib",
                            "-o", folder / f"{target}.rlib"], cwd=folder, check=True)


def draft(tmp, cross):
    path = tmp / "unknown"
    reply = run("port", "new", path, "--mcu", "Future32", "--level", "arch")
    plan = reply["inspection"]["capabilities"]
    assert plan["scope"] == "draft" and plan["status"] == "FAIL"
    assert plan["supports"] == {"standard": None, "protected": None}
    assert plan["hardware_status"] == "UNKNOWN" and plan["budget_timer"] is None
    assert not any(c["active"] for c in plan["checks"].values())
    assert not reply["implements_drivers"]
    run("port", "check", path, error="SS202")
    run("build", path, error="SS202")
    scaffold(Path(reply["output"]), cross)
    model = tmp / "cpu"
    run("port", "new", model, "--mcu", "QEMU_NRF51", "--level", "arch")
    cpu = run("port", "check", model)["capabilities"]
    assert cpu["scope"] == "cpu_reference" and cpu["hardware_status"] == "N/A"
    assert cpu["simulation"]["hardware_compare"] == "N/A"
    assert not cpu["supports"]["protected"] and cpu["budget_timer"] is None


def board(tmp, part, mhz, protected):
    path = tmp / part
    reply = run("port", "new", path, "--mcu", part)
    generated = Path(reply["output"])
    result = run("port", "check", path)
    cap = result["capabilities"]
    assert result["hardware_status"] == "UNKNOWN" and cap["hardware_status"] == "UNKNOWN"
    assert cap == load(generated / "capabilities.json") == reply["inspection"]["capabilities"]
    assert cap["mode"] == "Standard" and cap["scope"] == "board_plan"
    assert cap["supports"] == {"standard": True, "protected": protected}
    assert cap["status"] == "PASS" and cap["active_devices"] == []
    checks = cap["checks"]
    assert set(checks) == BASE | ISOLATED | OPTIONAL
    assert {k for k, v in checks.items() if v["active"]} == BASE
    assert all(checks[k]["status"] == "PASS" for k in BASE)
    assert all(checks[k]["status"] == "N/A" for k in ISOLATED | OPTIONAL)
    assert result["port_impact"]["review"] == "unchanged"
    system = path / "system.toml"
    old = system.read_bytes()
    if protected:
        shutil.copyfile(ROOT / "examples/protected_records/system.toml", system)
        report = run("port", "check", path)
        plan = report["capabilities"]
        assert plan["mode"] == "Protected" and plan["status"] == "PASS"
        assert plan["budget_timer"] == {
            "name": "TIM5", "channel": 1, "irq": 50, "bits": 32,
            "exclusive": True, "clock_hz": mhz * 1_000_000, "active": True,
        }
        assert {k for k, v in plan["checks"].items() if v["active"]} == BASE | ISOLATED
        assert set(report["port_impact"]["changed"]) == {"clock", "system"}
        assert "budget_stop" in report["port_impact"]["repeat"]
        if part == "STM32F407VET6":
            timer_svd(tmp, path)
    else:
        assert cap["budget_timer"] is None
        system.write_bytes(old.replace(b'"Standard"', b'"Protected"'))
        refusal = run("port", "inspect", path)["capabilities"]
        assert refusal["status"] == "FAIL"
        assert all(refusal["checks"][k]["status"] == "FAIL" for k in ISOLATED)
        run("port", "check", path, error="SS407")
    system.write_bytes(old)
    print("PASS port profile", part, "physical evidence unknown", flush=True)


def timer_svd(tmp, path):
    svd = tmp / "compare.svd"
    fixture = ("<device><peripherals><peripheral><name>TIM5</name><interrupt>"
               "<name>TIM5</name><value>50</value></interrupt></peripheral></peripherals></device>")
    svd.write_text(fixture, encoding="utf-8")
    assert run("port", "check", path, "--svd", svd)["capabilities"]["svd_status"] == "PASS"
    svd.write_text(fixture.replace(">50<", ">49<"), encoding="utf-8")
    bad = run("port", "inspect", path, "--svd", svd)
    assert bad["capabilities"]["svd_status"] == bad["capabilities"]["status"] == "FAIL"
    assert "TIM5 IRQ 50" in bad["differences"][0]
    run("port", "check", path, "--svd", svd, error="SS632")


def review(tmp):
    path = tmp / "STM32F407VET6"
    hardware = path / "hardware.toml"
    old = hardware.read_bytes()
    snapshot = path / ".ss/port/capabilities.json"
    initial = snapshot.read_bytes()
    for old_field, new_field, domain, check in [
        (b"Reference-HSI", b"OtherPCB", "board", "safe_outputs"),
        (b"flash_bytes = 524288", b"flash_bytes = 262144", "memory", "link_map"),
        (b"STM32F407VET6", b"STM32F407VGT6", "target", "context"),
    ]:
        hardware.write_bytes(old.replace(old_field, new_field))
        result = run("port", "check", path)["port_impact"]
        assert domain in result["changed"] and check in result["repeat"]
        assert result["review"] == ("full" if domain == "target" else "incremental")
        assert snapshot.read_bytes() == initial
    hardware.write_bytes(old)
    # Only an explicit generation updates the local draft baseline.
    damaged = load(snapshot)
    damaged["checks"]["budget_compare"]["supported"] = False
    snapshot.write_text(json.dumps(damaged), encoding="utf-8")
    report = run("port", "report", path)
    assert report["port_impact"]["baseline"] == "invalid"
    assert report["port_impact"]["review"] == "full"
    assert report["capabilities"]["checks"]["budget_compare"]["supported"]
    assert report["hardware_status"] == "UNKNOWN"
    assert report["execution"]["status"] == "UNKNOWN"
    run("port", "generate", path)
    assert snapshot.read_bytes() == initial
    hardware.write_bytes(old.replace(b"cpu_hz = 16000000", b"cpu_hz = 8000000"))
    invalid = run("port", "inspect", path)
    assert invalid["capabilities"]["status"] == "FAIL" and invalid["diagnostic"]["code"] == "SS203"
    assert invalid["port_impact"]["review"] == "full"
    hardware.write_bytes(old)
    assert run("port", "check", path)["port_impact"]["review"] == "unchanged"


def active_devices():
    result = run("port", "check", ROOT / "tests/hardware/h743")
    plan = result["capabilities"]
    assert "USART2" in plan["active_devices"] and "SDMMC1" not in plan["active_devices"]
    assert all(plan["checks"][key]["active"] for key in OPTIONAL)
    assert plan["hardware_status"] == "UNKNOWN"


def simulate(tmp):
    protected = tmp / "records"
    shutil.copytree(ROOT / "examples/protected_records", protected,
                    ignore=shutil.ignore_patterns(".ss", "target"))
    for project, marker in [(tmp / "STM32F103C8T6", "TICKS 3"), (protected, "RESULT 0 FAULTS 1")]:
        run_result = run("port", "test", project)
        assert marker in run_result["simulation"]["simulation"]
        assert run_result["execution"] == {"scope": "simulation", "status": "PASS",
                                            "physical_timer": "N/A", "physical_board": "N/A"}
        report = run("port", "report", project)
        assert report["hardware_status"] == "UNKNOWN"
        assert report["simulation"]["simulation"] and not report["firmware"]["available"]
        assert report["execution"] == run_result["execution"]
        assert report["capabilities"]["simulation"]["hardware_compare"] == "N/A"
        print("PASS QEMU", project.name, marker, flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    flags = argparse.ArgumentParser(description=__doc__)
    flags.add_argument("--cross", action="store_true", help="build the scaffold for M3 and M4/M7")
    flags.add_argument("--qemu", action="store_true", help="run Standard and Protected CPU probes")
    args = flags.parse_args()
    with TemporaryDirectory(prefix="port-contract-") as root:
        folder = Path(root)
        draft(folder, args.cross)
        for name, details in PARTS.items():
            board(folder, name, *details)
        review(folder)
        active_devices()
        if args.qemu:
            simulate(folder)
    print("PASS port template, capabilities, SVD, active peripherals and incremental checks")
