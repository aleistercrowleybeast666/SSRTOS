"""Driver manifest import, ordinary C/Rust dispatch, link and replay controls."""
import argparse
import copy
import json
from pathlib import Path
import tempfile
import tomllib

from editor import run, ROOT


def store(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def attach(project, name, app="probe", *args, error=None):
    return run("driver", "add", project, name, "--app", app, *args, error=error)


def example(project):
    run("new", project, "driver")
    sys = project / "system.toml"
    hw = project / "hardware.toml"
    file = project / "driver.toml"
    registered = run("driver", "list", project)
    app, = registered["applications"]
    assert app["initialization"] == ["Max6675_WaitConversion"] and app["app"] == "sensor"
    recipe = app["packages"][0]
    text = file.read_text(encoding="utf-8")
    assert recipe == tomllib.loads(text)
    attach(project, "driver.toml", "sensor", error="SS032")
    bare = sys.read_text().split("[[apps.drivers]]")[0]
    bare = bare.replace('"sensor.c", "max6675.c", "conversion.c"', '"sensor.c"')
    bare = "# keep source annotations\n" + bare.split("\npermissions =")[0]
    store(sys, bare)
    original = hw.read_bytes()
    attach(project, "driver.toml", "sensor", error="SS339")
    attach(project, "driver.toml", "nobody", error="SS032")
    args = (project, "driver.toml", "sensor", "--grant")
    plan = attach(*args)
    assert not plan["applied"] and plan["package"] == recipe
    assert plan["added_sources"] == ["max6675.c", "conversion.c"]
    cap, = plan["added_permissions"]
    assert cap == {"device": "SPI1", "first": 0, "last": 0, "exclusive": True, "rights": ["read", "write"]}
    assert sys.read_text() == bare and hw.read_bytes() == original
    for path in ["../driver.toml", "x/../driver.toml", "c:/driver.toml", "/driver.toml",
                 ".ss/driver.toml", "AUX/driver.toml", "driver.TOML", "missing/driver.toml"]:
        attach(project, path, "sensor", "--grant", error="SS030")
    for before, after, code in [
        ("format = 1", "format = 2", "SS336"),
        ("format = 1", 'command = "ignored"', "SS031"),
        ('"0.1.0"', '"1.x.0"', "SS336"),
        ('"0.1.0"', '"00.1.0"', "SS336"),
        ("max6675.c", "../../max6675.c", "SS030"),
        ("max6675.c", "max6675.o", "SS030"),
        ("conversion.c", "missing.c", "SS030"),
        ("max6675.c", "max6675.c\" , \"max6675.c", "SS336"),
        ("Max6675_WaitConversion", "Reset_Handler", "SS336"),
        ("Max6675_WaitConversion", "Max6675_Call();", "SS336"),
        ("1000", "500", "SS338"),
        ("STM32F407VGT6", "STM32H743ZIT6", "SS338"),
        ("spi_transfer_word", "nonexistent", "SS031"),
        ("spi_transfer_word", "i2c_write", "SS338"),
        ("last = 0", "last = 1", "SS338"),
        ("mode = 1", "mode = 3", "SS338"),
        ("dependencies = {}", 'dependencies = {Other="1.2.3"}', "SS337"),
    ]:
        assert before in text
        store(file, text.replace(before, after))
        attach(*args, "--apply", error=code)
        assert sys.read_text() == bare and hw.read_bytes() == original
    store(file, text)
    source = project / "conversion.c"
    content = source.read_bytes()
    source.write_bytes(content + b"\n")
    attach(*args, "--apply", "--expect", plan["plan"], error="SS023")
    source.write_bytes(content)
    assert sys.read_text() == bare
    result = attach(*args, "--apply", "--expect", plan["plan"])
    assert result["applied"] and result["saved"] == ["system.toml"] and hw.read_bytes() == original
    assert (Path(result["backup"]) / "system.toml").read_text() == bare
    assert sys.read_text().startswith("# keep source annotations")
    assert run("driver", "list", project) == registered
    # Only the two project files determine the build. Keep source code,
    # remove the optional importer input in our temporary copy.
    file.unlink()
    assert run("driver", "list", project) == registered
    assert run("validate", project)["system"]["apps"][0]["permissions"] == [cap]
    return project


def manifest(name, filename, needs):
    deps = ('{' + needs + '="1.2.3"}') if needs else "{}"
    return f'''format=1
name="{name}"
license="NOASSERTION"
targets=["STM32F407VGT6"]
version="1.2.3"
sources=["{filename}"]
init="{name}_Init"
dependencies={deps}
conditions=["Synthetic sequence, single caller only."]
requires=[]
'''


START = """#include "ss_core.h"

static unsigned s_sequence;
static unsigned s_epoch;

SsResult Begin_Record(unsigned step)
{
    if (step != s_sequence + 1u)
    {
        return SS_INVALID;
    }
    s_sequence = step;
    return (step == 2u && s_epoch == 1u) ? SS_TIMEOUT : SS_OK;
}

unsigned Begin_Progress(void)
{
    return s_sequence;
}

SsResult Begin_Init(void)
{
    s_sequence = 0;
    ++s_epoch;
    return Begin_Record(1u);
}
"""
MIDDLE = '''#![no_std]
include!(env!("SS_APP_CONFIG"));

extern "C" {
    fn Begin_Record(step: u32) -> i32;
}

#[no_mangle]
pub extern "C" fn Middle_Init() -> i32 {
    // SAFETY: fixed-width value argument and result in this fixture.
    unsafe { Begin_Record(2) }
}

#[no_mangle]
pub extern "C" fn Middle_Retry() -> i32 {
    match drivers_initialize() {
        Ok(()) => 0,
        Err(error) => error.0,
    }
}
'''
TAIL = """#include "ss_core.h"
SsResult Begin_Record(unsigned step);

SsResult Tail_Init(void)
{
    return Begin_Record(3u);
}
"""
PROBE = """#include "ss_drivers.h"
#include "ss_test.h"
#include "ss_kernel.h"

unsigned Begin_Progress(void);
SsResult Middle_Retry(void);
static volatile unsigned s_result;

void Probe_Run(void)
{
    const SsResult first = ss_driver_package_init();
    s_result = (first != SS_TIMEOUT || Begin_Progress() != 2u) ? 1u : 0u;
    if (Middle_Retry() != SS_OK || Begin_Progress() != 3u)
    {
        s_result |= 2u;
    }
#if SS_SIMULATION
    ss_arch_simulation_end(s_result);
#else
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}
"""

def sequence(project):
    project.mkdir()
    store(project / "probe.c", PROBE)
    store(project / "hardware.toml", (ROOT / "examples/minimal/hardware.toml").read_text())
    store(project / "system.toml", """version=1
name="packages"
mode="Standard"
[kernel]
tick_hz=1000
mpu=true
recovery=true
enforce_permissions=true
[build]
opt="s"
lto=false
[self_test]
expected_faults=0
[[apps]]
name="probe"
flash_bytes=16384
ram_bytes=8192
sources=["probe.c"]
threads=[{entry="Probe_Run", priority=4, stack_bytes=2048}]
""")
    cases = [("Begin", "begin.c", START, None), ("Middle", "step.rs", MIDDLE, "Begin"),
             ("Tail", "tail.c", TAIL, "Middle")]
    for name, file, text, dep in cases:
        store(project / name / file, text)
        store(project / name / "driver.toml", manifest(name, file, dep))
    system = project / "system.toml"
    separated = system.read_bytes()
    # A package with no requested rights still must not acquire privileged
    # execution by being added to a single-link application.
    flat = separated.replace(b"mpu=true", b"mpu=false").replace(b"recovery=true", b"recovery=false")
    system.write_bytes(flat)
    try:
        attach(project, "Begin/driver.toml", error="SS336")
        attach(project, "Begin/driver.toml", "probe", "--apply", error="SS336")
        assert system.read_bytes() == flat
    finally:
        system.write_bytes(separated)
    attach(project, "Tail/driver.toml", error="SS337")
    for name, _, _, _ in cases:
        attach(project, name + "/driver.toml", "probe", "--apply")
    editor = run("editor", project)
    proposal = {"revision": editor["revision"], "model": editor["model"]}
    app = proposal["model"]["system"]["apps"][0]
    app["drivers"].reverse()
    for mutate, code in [
        (lambda d: d[2]["dependencies"].update(Tail="1.2.3"), "SS337"),
        (lambda d: d[1]["dependencies"].update(Begin="2.0.0"), "SS337"),
        (lambda d: d[0]["sources"].append("Begin/begin.c"), "SS336"),
        (lambda d: d[0].update(init="Probe_Run"), "SS336"),
        (lambda d: d[0].update(init="ss_kernel_time_now"), "SS336"),
    ]:
        bad = copy.deepcopy(proposal)
        mutate(bad["model"]["system"]["apps"][0]["drivers"])
        run("draft", project, data=bad, error=code)
    # Reject a manually edited inventory too, including a downgrade through
    # the editor after a valid import.
    bad = copy.deepcopy(proposal)
    bad["model"]["system"]["kernel"].update(mpu=False, recovery=False)
    run("draft", project, data=bad, error="SS336")
    run("save", project, data=proposal)
    result, = run("driver", "list", project)["applications"]
    assert result["initialization"] == ["Begin_Init", "Middle_Init", "Tail_Init"]
    assert result["packages"][0]["name"] == "Tail"
    run("generate", project)
    return project


def matrix(project):
    system = project / "system.toml"
    original = system.read_bytes()
    flat = original.replace(b"mpu=true", b"mpu=false").replace(b"mpu = true", b"mpu = false")
    flat = flat.replace(b"recovery=true", b"recovery=false").replace(b"recovery = true", b"recovery = false")
    assert flat != original
    try:
        system.write_bytes(flat)
        for action in ("validate", "build", "test"):
            run(action, project, error="SS336")
    finally:
        system.write_bytes(original)
    for sim in [False, True]:
        result = run("test" if sim else "build", project)
        if sim:
            assert "RESULT 0 FAULTS 0" in result["simulation"]
        check = run("verify", project, *(["--simulation"] if sim else []))
        folder = project / ".ss" / ("simulation" if sim else "build")
        image = json.loads((folder / "image.json").read_bytes())
        app, = image["applications"]
        assert [d["name"] for d in app["drivers"]] == ["Begin", "Middle", "Tail"]
        assert all(d["entry"] & 1 for d in app["drivers"])
        assert (folder / "app_0/app.elf").is_file()
        assert check["image"] == "IMAGE_CONSISTENT"
        print("PASS mixed package sequence, flat link denied, separated simulation", sim)
    # Definition with the correct name but a data symbol instead of a hook.
    store(project / "Tail/tail.c", "volatile unsigned Tail_Init = 1;")
    error = run("build", project, error="SS503")
    assert "Tail_Init" in error["message"]
    # Defer the package call. Without any branch relocation, EXTERN keeps the
    # data object but the image verifier still rejects it as an initializer.
    store(project / "probe.c", '#include "ss_kernel.h"\n'
          'void Probe_Run(void) { for (;;) { (void)ss_kernel_time_sleep(1u); } }\n')
    store(project / "Middle/step.rs", MIDDLE.rsplit('#[no_mangle]', 1)[0])
    error = run("build", project, error="SS430")
    assert "invalid or ambiguous driver initializer" in error["message"]
    store(project / "probe.c", PROBE)
    store(project / "Middle/step.rs", MIDDLE)
    store(project / "Tail/tail.c", TAIL)
    run("verify", project)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-packs-") as home:
        root = Path(home)
        pack = example(root / "thermocouple")
        print("PASS driver preview, pinned inputs, permission opt-in, backup, no manifest at build time")
        project = sequence(root / "sequence")
        print("PASS order independence, version, cycle, ownership, configuration and source controls")
        if args.matrix:
            run("build", pack)
            run("verify", pack)
            matrix(project)


if __name__ == "__main__":
    main()
