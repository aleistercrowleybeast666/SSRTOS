"""Check firmware completion, exception counts and transactional errors."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from editor import run, ROOT


def check(home):
    project = home / "app_check"
    run("new", project, "minimal")
    file = project / "blink.c"
    system = project / "system.toml"
    source = """#include "ss_test.h"
#include "ss_kernel.h"

void Blink_Run(void)
{
#if SS_SIMULATION
    ss_arch_simulation_end(0u);
#else
    (void)ss_kernel_time_sleep(1u);
#endif
}
"""
    file.write_text(source)
    text = system.read_text() + "\n[self_test]\nexpected_faults = 0\n"
    system.write_text(text)
    run("build", project)
    target = project / ".ss/build/firmware.elf"
    normal = subprocess.check_output(["arm-none-eabi-nm", target])
    assert b"ss_arch_test_finish" not in normal and b"ss_arch_simulation_end" not in normal
    for wrong in [1, 33]:
        system.write_text(text.replace("expected_faults = 0", f"expected_faults = {wrong}"))
        run("validate", project, error="SS331")
    system.write_text(text)
    passed = run("test", project)
    assert "RESULT 0 FAULTS 0" in passed["simulation"]
    simulation = project / ".ss/simulation"
    prior = (simulation / "evidence.json").read_bytes()
    assert not (simulation / "qemu.log").read_bytes().startswith(b"FAIL")
    file.write_text(source.replace("simulation_end(0u)", "simulation_end(73u)"))
    failure = run("test", project, error="SS508")
    assert "RESULT 73 FAULTS 0" in failure["message"], failure
    assert (simulation / "evidence.json").read_bytes() == prior
    file.write_text(source)
    checked = run("verify", project, "--simulation")
    assert checked["bin_sha256"] == json.loads((simulation / "image.json").read_bytes())["bin_sha256"]
    print("PASS self-test endpoint, invalid settings, nonzero result, previous evidence and ordinary firmware", flush=True)

    fault = home / "app_fault"
    shutil.copytree(ROOT / "tests/simulation/memory", fault, ignore=shutil.ignore_patterns(".ss"))
    system = fault / "system.toml"
    text = system.read_text()
    for n in [3, 5]:
        system.write_text(text.replace("expected_faults = 4", f"expected_faults = {n}"))
        error = run("test", fault, error="SS508")
        assert "FAULT 4 kind=4" in error["message"]
        if n == 5:
            assert "RESULT 0 FAULTS 4" in error["message"]
    system.write_text(text)
    assert "RESULT 0 FAULTS 4" in run("test", fault)["simulation"]
    print("PASS extra, missing and exactly expected MPU exceptions in a copied project", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss firmware result ") as name:
        check(Path(name))
