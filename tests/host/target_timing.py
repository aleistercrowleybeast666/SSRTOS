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
    if template.startswith(("QEMU_", "ARM_")):
        run("port", "new", path, "--level", "arch", "--mcu", template)
        hardware = (path / "hardware.toml").read_text(encoding="utf-8")
    else:
        hardware = (ROOT / "examples" / template / "hardware.toml").read_text(encoding="utf-8")
    system = (REFERENCE / "system.toml").read_text(encoding="utf-8")
    original = tomllib.loads(system)
    selected = tomllib.loads(INPUT.read_text(encoding="utf-8"))["profiles"][profile]
    rate = tomllib.loads(hardware)["cpu_hz"]
    nominal = selected["core_hz"]
    # Test-only hypotheses. Scale to the model clock without claiming real WCET.
    if nominal != rate:
        for key, value in selected["bounds"].items():
            if key.endswith("_cycles") or key == "min_cpu_hz":
                selected["bounds"][key] = (value * rate + nominal - 1) // nominal
    selected["bounds"]["mpu_cycles"] = 0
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
    assert (r["latency"]["target"]["fpu"] is not None) == (profile in ("v8mf", "v81mf"))
    assert not r["latency"]["target"]["mpu"]
    for action, kind in (("build", "build"), ("test", "simulation")):
        result = run(action, path)
        assert result["image"] == "IMAGE_CONSISTENT"
        if action == "test":
            assert "RESULT 0 FAULTS 0" in result["simulation"]
        verify = run("verify", path, *(["--simulation"] if kind == "simulation" else []))
        assert verify["verification"]["status"] == "PASS" and verify["verification"]["scope"] == "artifact"
        assert result["lean_theorems"] == verify["lean_theorems"] > 0
        model = run("report", path, *(["--simulation"] if kind == "simulation" else []))["lean"]
        queue = model["ready_queue"]
        assert queue["thread_slots"] == queue["priority_visits_at_most"] == queue["thread_tests_at_most"] == 2
        assert queue["theorem"] in model["transitive_axioms"] and not queue["cycles_measured"]
        print("PASS", r["mcu"], r["cpu"], kind, result["flash_programmed"], "B flash,",
              result["ram_reserved"], "B RAM,", result["lean_theorems"], "theorems", flush=True)


if __name__ == "__main__":
    import sys
    cases = [("QEMU_AN505", "v8mf"), ("QEMU_AN547", "v81mf"), ("ARM_M23_REF", "baseline"),
             ("ARM_M1_REF", "v6m"), ("ARM_M35P_REF", "v8mf"), ("ARM_M52_REF", "v81mf"),
             ("ARM_M85_REF", "v81mf"), ("m0", "v6m"), ("m0plus", "v6m"), ("f103", "m3")]
    assert set(sys.argv[1:]).issubset(dict(cases))
    for name, key in cases:
        if len(sys.argv) > 1 and name not in sys.argv[1:]:
            continue
        with tempfile.TemporaryDirectory(prefix="SSRTOS periodic jobs ") as d:
            exercise(Path(d)/"generated" if name.startswith(("QEMU_", "ARM_")) else Path(d), name, key)
