"""Storage, diagnostics and scheduling classes. No physical I/O."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from editor import ROOT, run

MOCK_SPI = """
[bindings]
archive = "SPI1"
sensor = "SPI1"
[pins]
PA4 = "SPI1_CS"
PA5 = "SPI1_SCK"
PA6 = "SPI1_MISO"
PA7 = "SPI1_MOSI"

[[devices]]
name = "SPI1"
pins = ["PA4", "PA5", "PA6", "PA7"]
settings = { init = 1, stepped = 1 }
"""
GRANT = 'permissions = [{ device = "archive", rights = ["read", "write"], exclusive = true }]\n'


def native(tmp):
    for opt in ("0", "2"):
        exe = tmp / f"service_{opt}.exe"
        subprocess.run(["gcc", "-std=c11", "-O" + opt, "-Wall", "-Wextra", "-Wconversion",
                        "-Werror", "-Wpedantic", "-I", ROOT / "sdk/c/include",
                        Path(__file__).with_suffix(".c"), ROOT / "sdk/c/src/ss_storage.c",
                        ROOT / "sdk/c/src/ss_diagnostics.c", "-o", exe], check=True)
        subprocess.run([exe], timeout=10, check=True)


def configuration(project):
    run("new", project, "multiboard_demo")
    system = project / "system.toml"
    hardware = project / "hardware.toml"
    text, hw = (f.read_text("utf8") for f in (system, hardware))
    rejected = 0

    def validate(src, error=None):
        nonlocal rejected
        system.write_text(src, encoding="utf8")
        run("validate", project, error=error)
        rejected += int(error is not None)

    validate(text)
    for old, new in [
        ('owner = "recorder"', 'owner = "sampler"'),
        ('app = "sampler"', 'app = "recorder"'),
        ('request = "sampler.request"', 'request = "sampler.log"'),
        ('response = "recorder.response"', 'response = "sampler.request"'),
        ('backend = "Ram"', 'backend = "Rom"'),
        ('backend = "Ram"', 'backend = "Device"'),
        ('backend = "Ram"', 'backend = "Ram"\ndevice = "archive"'),
        ("timeout_ticks = 100", "timeout_ticks = 0"),
        ("max_age_ticks = 100", "max_age_ticks = 0"),
        ("capacity = 1", 'capacity = 1\noverflow = "drop_oldest"'),
        ('kind = "Binary"', 'kind = "Fault"'),
        ('source = "sampler.data"', 'source = "sampler.log"'),
        ('source = "sampler.fault"', 'source = "unknown.fault"'),
    ]:
        assert old in text
        validate(text.replace(old, new, 1), "SS328")
    validate(text.replace("StorageResponse", "StorageRequest"), "SS328")
    validate(text.replace("schema_version = 1", "schema_version = 2"), "SS328")
    validate(text.replace("message_bytes = 64", "message_bytes = 32"), "SS328")
    validate(text + '\n[[topics]]\nname = "mirror"\nsource = "sampler.request"\n', "SS328")
    validate(text.replace("capacity = 1", 'capacity = 1\noverflow = "block"', 1), "SS320")
    validate(text.replace("HardRt", "Fast"), "SS101")
    optional = text.replace('rt_class = "BestEffort", stack_bytes = 8192, budget_ticks = 12, '
                            'replenish_ticks = 40, deadline_ticks = 40,', 'rt_class = "BestEffort", '
                            'stack_bytes = 8192, budget_ticks = 12, replenish_ticks = 40,')
    assert optional != text
    validate(optional)
    validate(optional.replace("BestEffort", "SoftRt"), "SS313")
    validate(optional.replace("BestEffort", "HardRt"), "SS313")
    validate(temporary := optional.replace('rt_class = "BestEffort", ', '').replace("SoftRt", "BestEffort"))
    validate(temporary.replace("budget_ticks = 12", "budget_ticks = 0"), "SS313")
    validate(text.replace("HardRt", "BestEffort").replace("budget_ticks = 15", "budget_ticks = 0", 1), "SS310")
    validate(text.replace('backend = "Ram"', 'backend = "Rom"').replace("write = true", "write = false"))
    hardware.write_text(hw + MOCK_SPI, encoding="utf8")
    physical = text.replace('backend = "Ram"', 'backend = "Device"\ndevice = "archive"')
    validate(physical, "SS328")
    granted = physical.replace('name = "recorder"\n', 'name = "recorder"\n' + GRANT)
    validate(granted)
    validate(granted.replace("exclusive = true", "exclusive = false"), "SS328")
    validate(granted.replace('name = "sampler"\n', 'name = "sampler"\n' + GRANT.replace("archive", "sensor")),
             "SS316")
    validate(granted.replace('device = "archive"', 'device = "unknown"', 1), "SS328")
    # A service-only change cannot grant access to another application's controller.
    validate(physical.replace('name = "sampler"\n', 'name = "sampler"\n' + GRANT), "SS328")
    hardware.write_text(hw, encoding="utf8")
    validate(text)
    run("generate", project)
    out = project / ".ss/generated"
    plan = json.loads((out / "services.json").read_bytes())
    assert plan["implicit_threads"] == 0
    a, b = plan["apps"]
    assert a["threads"][0]["rt_class"] == "HardRt" and b["rt_class"] == "SoftRt"
    assert b["threads"][0]["rt_class"] == "BestEffort" and b["budget_ticks"] == 15
    assert len(plan["background"]["diagnostic_streams"]) == 3
    assert plan["background"]["storage"]["links"][0]["request"]["payload_bytes"] == 64
    assert "SS_STORAGE_CLIENT_INIT" in (out / "app_0/ss_services.h").read_text()
    assert "SS_STORAGE_SERVER_SAMPLER_INIT" in (out / "app_1/ss_services.h").read_text()
    print("PASS", rejected, "rejected plans, owner alias, direction, inheritance and generated lane bindings")


def integration(project):
    file = project / "system.toml"
    text = file.read_text("utf8")
    for mode in ("Protected", "Standard"):
        system = text.replace('"Protected"', '"' + mode + '"')
        if mode == "Protected":
            start = system.index('entry = "Recorder_Run"')
            system = system[:start] + system[start:].replace("deadline_ticks = 40, ", "", 1)
        file.write_text(system, encoding="utf8")
        run("test", project)
        assert run("verify", project, "--simulation")["verification"]["status"] == "PASS"
        out = project / ".ss/simulation"
        lean = (out / "lean.log").read_text("utf8")
        assert all("SS.cfgRoute" + str(n) in lean for n in (0, 1)) and "sorryAx" not in lean
        if mode == "Protected":
            assert "SS.cfgBestEffort0" in lean and "SS.cfgDeadline0" in lean
        commands = (out / "commands.json").read_text("utf8")
        for name in ("ss_storage.c", "ss_diagnostics.c"):
            assert commands.count(name) == 2
        print("PASS", mode, "16 request/response cycles, MPU, two private copies and all route certificates")
    flat = text.replace('"Protected"', '"Standard"').replace("mpu = true", "mpu = false")
    flat = flat.replace("recovery = true", "recovery = false").replace('recovery = "stop_app"', "")
    flat = flat.replace('opt = "0"', 'opt = "s"').replace("lean = true", "lean = false")
    file.write_text(flat, encoding="utf8")
    run("test", project)
    assert run("verify", project, "--simulation")["verification"]["status"] == "PASS"
    commands = (project / ".ss/simulation/commands.json").read_text("utf8")
    assert commands.count("ss_storage.c") == commands.count("ss_diagnostics.c") == 1
    print("PASS flat Standard with shared text and caller-owned state")
    # Blank builds need no service objects.
    mini = project.parent / "mini"
    run("new", mini, "minimal")
    run("build", mini)
    commands = (mini / ".ss/build/commands.json").read_text("utf8")
    assert "ss_storage.c" not in commands and "ss_diagnostics.c" not in commands
    assert not list((mini / ".ss/build").glob("app_*/ss_services.h"))
    print("PASS disabled service objects and bindings omitted")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--integration", action="store_true", help="run both MPU profiles on QEMU")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-services-") as tmp:
        root = Path(tmp)
        native(root)
        configuration(root / "service_io")
        if args.integration:
            integration(root / "service_io")
