"""Check MPU context preservation and a synthetic frame rejection on QEMU.

The negative fixture substitutes a validation result in a private SDK copy.
There is no fault-injection option in the production scheduler or public ABI.
"""
import os
import shutil
import tempfile
from pathlib import Path

from editor import ROOT, run


def check_preservation(work):
    project = work / "mpu-context"
    shutil.copytree(ROOT / "tests/simulation/f407", project,
                    ignore=shutil.ignore_patterns(".ss"))
    system = project / "system.toml"
    source = system.read_text(encoding="utf-8").replace(
        "[kernel]", "[kernel]\nmpu = true\nenforce_permissions = true\nrecovery = true")
    source = source.replace('name = "probe"', 'name = "probe"\nflash_bytes = 32768\nram_bytes = 16384')
    system.write_text(source, encoding="utf-8")
    run("validate", project, error="SS404")
    for opt, lto in [("s", "false"), ("0", "false")]:
        system.write_text(source.replace('opt = "s"', f'opt = "{opt}"').replace("lto = true", "lto = " + lto),
                          encoding="utf-8")
        result = run("test", project)
        assert "RESULT 0 FAULTS 0" in result["simulation"]
        run("verify", project, "--simulation")
        print(f"PASS MPU C/Rust thread context, notification and high FP registers, O{opt}, LTO {lto}",
              flush=True)


def check_rejection(work):
    sdk = work / "test-sdk"
    project = work / "rejected-frame"
    project.mkdir()
    for path in ["core", "kernel", "multicore", "app", "comm", "driver", "dynamic",
                 "service", "platform", "arch", "sdk/c", "sdk/rust", "tools/cli",
                 "tools/verify", "tools/config", "tools/profiles", "tools/port",
                 "proof", "tests/simulation/include"]:
        shutil.copytree(ROOT / path, sdk / path,
                        ignore=shutil.ignore_patterns(".lake", ".ss", "target", "__pycache__"))
    for file in ["Cargo.toml", "Cargo.lock"]:
        shutil.copyfile(ROOT / file, sdk / file)
    src = sdk / "arch/arm/runtime.rs"
    plain = src.read_text(encoding="utf-8")
    marker = "fn restorable(&self, id: usize) -> bool {"
    assert plain.count(marker) == 1
    # Model two invalid candidates on the same dispatch. The first is stopped.
    # The second is rejected until the bounded restart policy stops retrying.
    src.write_text(plain.replace(marker, marker + "\n        if id < 2 { return false; }"), encoding="utf-8")
    shutil.copyfile(ROOT / "tests/simulation/f407/hardware.toml", project / "hardware.toml")
    (project / "system.toml").write_text("""
version = 1
name = "rejection"
mode = "Standard"

[kernel]
mpu = true
recovery = true
enforce_permissions = true
tick_hz = 1000

[build]
opt = "s"
lto = false

[self_test]
expected_faults = 0

[[apps]]
name = "stopped"
sources = ["stopped.c"]
flash_bytes = 32768
ram_bytes = 8192
recovery = "stop_app"
threads = [{entry="Stopped_Run",priority=1,stack_bytes=2048}]

[[apps]]
name = "retry"
sources = ["retry.c"]
flash_bytes = 32768
ram_bytes = 8192
recovery = "restart_app"
threads = [{entry="Retry_Run",priority=2,stack_bytes=2048}]

[[apps]]
name = "supervisor"
sources = ["supervisor.c"]
flash_bytes = 32768
ram_bytes = 8192
supervises = ["stopped", "retry"]
recovery = "stop_app"
threads = [{entry="Supervisor_Run",priority=3,stack_bytes=2048}]
""", encoding="utf-8")
    for app in ("Stopped", "Retry"):
        (project / (app.lower() + ".c")).write_text(
            '#include "ss_test.h"\nvoid ' + app + '_Run(void) { ss_arch_simulation_end(12u); }\n',
            encoding="utf-8")
    (project / "supervisor.c").write_text("""
#include "ss_config.h"
#include "ss_app.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

void Supervisor_Run(void)
{
    SsAppStatus a;
    SsAppStatus b;
    if (ss_kernel_time_sleep(2) != SS_OK ||
        ss_app_status(SS_PEER_STOPPED, &a) != SS_OK ||
        ss_app_status(SS_APP_RETRY, &b) != SS_OK ||
        a.phase != SS_APP_STOPPED || b.phase != SS_APP_STOPPED ||
        a.faults != 1u || b.faults != 3u || a.generation != 1u || b.generation != 3u)
    {
        ss_arch_simulation_end(1u);
    }
    for (uint32_t age = 0; age < 4; ++age)
    {
        SsFault event;
        if (ss_kernel_fault_read(age, &event) != SS_OK ||
            event.kind != 0x82u || event.pc || event.status || event.address ||
            event.generation != (age == 3u ? 1u : 3u - age) ||
            event.app != (age == 3u ? SS_PEER_STOPPED : SS_APP_RETRY) ||
            event.exception_return != UINT32_C(0xfffffffd))
        {
            ss_arch_simulation_end(2u + age);
        }
    }
    ss_arch_simulation_end(0u);
}
""", encoding="utf-8")
    previous = os.environ.get("SSRTOS_SDK")
    try:
        os.environ["SSRTOS_SDK"] = str(sdk)
        result = run("test", project)
        assert "RESULT 0 FAULTS 0" in result["simulation"]
        run("verify", project, "--simulation")
        header = (project / ".ss/simulation/app_2/ss_config.h").read_text(encoding="utf-8")
        assert "#define SS_PEER_STOPPED " in header and "#define SS_APP_STOPPED " not in header
        assert "#define SS_PEER_RETRY " in header and "#define SS_APP_RETRY " in header
    finally:
        if previous is not None:
            os.environ["SSRTOS_SDK"] = previous
        else:
            os.environ.pop("SSRTOS_SDK", None)
    print("PASS modeled saved-frame rejection, bounded restarts, independent supervisor resumed", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss-frames-") as folder:
        check_preservation(Path(folder))
        check_rejection(Path(folder))
