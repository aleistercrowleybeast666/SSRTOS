"""Build and run independent copies of tutorial projects via the editor API."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from editor import ROOT, run

TUTORIALS = ("c_app", "rust_app", "mixed", "ipc", "dynamic", "components", "bus",
             "protected_memory", "protected_timing", "protected_device", "protected_recovery", "protected_access",
             "comprehensive", "realtime", "m0", "m0plus", "m33", "frames", "blocks", "events",
             "rust_dynamic", "rust_console", "services", "telemetry", "firmware_check")


def check(home, name):
    project = home / ("Demo_" + name)
    run("new", project, name)
    assert not (project / ".ss").exists()
    assert sorted(p.name for p in project.glob("*.toml")) == ["hardware.toml", "system.toml"]
    model = run("validate", project)
    system = model["system"]
    assert system["name"] == project.name
    count = system["self_test"]["expected_faults"]
    if name == "firmware_check":
        assert system["apps"][0]["libraries"] == ["update"]
        assert not system["apps"][0]["permissions"]
        assert (project / "fixture.rs").is_file()
    if name == "telemetry":
        assert system["apps"][0]["libraries"] == ["fat", "udp"]
        state = run("editor", project)
        for field, value in (("sources", ["recorder.c"]), ("libraries", ["fat", "fat"])):
            edit = json.loads(json.dumps(state["model"]))
            edit["system"]["apps"][0][field] = value
            run("save", project, data=dict(model=edit, base=state["raw"], revision=state["revision"]),
                error="SS329")
            assert run("editor", project) == state
    protected = system["mode"] == "Protected"
    flags = ["--protected-dev"] if protected else []
    if protected:
        run("build", project, error="SS403")
    for command in ["build", "test"]:
        sim = command == "test"
        result = run(command, project, *flags)
        assert result["image"] == "IMAGE_CONSISTENT"
        if sim:
            assert f"RESULT 0 FAULTS {count}" in result["simulation"]
        target = project / ".ss" / ("simulation" if sim else "protected-dev" if protected else "build")
        symbols = subprocess.check_output(["arm-none-eabi-nm", target / "firmware.elf"])
        assert (b"ss_arch_simulation_end" in symbols) == sim
        assert (b"ss_arch_test_finish" in symbols) == sim
        if protected:
            assert result["status"] == "PROTECTED_DEV_UNVERIFIED"
            assert result["lean_theorems"] > 0
            for app in range(len(system["apps"])):
                app_elf = target / f"app_{app}" / "app.elf"
                symbols = subprocess.check_output(["arm-none-eabi-nm", app_elf])
                assert (b"ss_arch_simulation_end" in symbols) == sim
                assert (b"Stack_Descend" in symbols) == (sim and system["apps"][app]["name"] == "stack")
        checked = run("verify", project, *flags, *(["--simulation"] if sim else []))
        assert not checked["verified_protected"] and not checked["hardware_verified"]
        assert checked["bin_sha256"] == json.loads((target / "image.json").read_bytes())["bin_sha256"]
        print(f"PASS {name} {command} {result['flash_programmed']} B flash, "
              f"{result['ram_reserved']} B RAM, {count if sim else '-'} exceptions", flush=True)


def main(names):
    listed = {p["id"] for p in run("catalog")["templates"]}
    assert {p.parent.name for p in (ROOT / "examples").glob("*/system.toml")} == listed
    with tempfile.TemporaryDirectory(prefix="ss demo projects ") as temp:
        for name in names:
            assert name in listed
            check(Path(temp), name)


if __name__ == "__main__":
    main(sys.argv[1:] or TUTORIALS)
