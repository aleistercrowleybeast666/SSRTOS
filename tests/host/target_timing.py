"""Build the same periodic jobs for no-MPU targets and run QEMU."""
from pathlib import Path
import shutil
import tempfile
import tomllib
from editor import ROOT, run
from latency import crosscheck

REFERENCE = ROOT / "examples/realtime"
INPUT = ROOT / "proof/targets.toml"


def adapt(path, template, profile):
    hardware = (ROOT / "examples" / template / "hardware.toml").read_text(encoding="utf-8")
    system = (REFERENCE / "system.toml").read_text(encoding="utf-8")
    original = tomllib.loads(system)
    selected = tomllib.loads(INPUT.read_text(encoding="utf-8"))["profiles"][profile]
    assert tomllib.loads(hardware)["cpu_hz"] == selected["core_hz"]
    system = system.replace("mpu = true", "mpu = false").replace("enforce_permissions = true", "enforce_permissions = false")
    system = system.replace("flash_bytes = 8192\nram_bytes = 8192\n", "")
    for key, old in original["kernel"]["latency"].items():
        before = f"\n{key} = {old}\n"
        assert system.count(before) == 1
        system = system.replace(before, f"\n{key} = {selected['bounds'][key]}\n")
    (path / "hardware.toml").write_text(hardware, encoding="utf-8", newline="\n")
    (path / "system.toml").write_text(system, encoding="utf-8", newline="\n")
    shutil.copyfile(REFERENCE / "control.c", path / "control.c")


def exercise(path, template, profile):
    adapt(path, template, profile)
    options = ("--strict", "--require-latency")
    r = run("realtime", path, *options)
    assert r == run("realtime", path, "--check", *options)
    crosscheck(path, r)
    assert r["deadline_certificates"] == 2
    assert r["latency"]["target"]["fpu"] is None
    assert not r["latency"]["target"]["mpu"]
    for action, kind in (("build", "build"), ("test", "simulation")):
        result = run(action, path)
        assert result["image"] == "IMAGE_CONSISTENT"
        if action == "test":
            assert "RESULT 0 FAULTS 0" in result["simulation"]
        verify = run("verify", path, *(["--simulation"] if kind == "simulation" else []))
        assert not verify["hardware_verified"] and not verify["verified_protected"]
        assert result["lean_theorems"] == verify["lean_theorems"] > 0
        print("PASS", r["mcu"], r["cpu"], kind, result["flash_programmed"], "B flash,",
              result["ram_reserved"], "B RAM,", result["lean_theorems"], "theorems", flush=True)


if __name__ == "__main__":
    for name, key in [("m0", "v6m"), ("m0plus", "v6m"), ("f103", "m3")]:
        with tempfile.TemporaryDirectory(prefix="SSRTOS periodic jobs ") as d:
            exercise(Path(d), name, key)
