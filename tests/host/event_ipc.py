"""Static events. The compiler is free to choose any valid propagation order."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from editor import ROOT, run
from image_check import alter
from thumb import VERIFIER


def exercise(project):
    run("new", project, "events")
    cfg = project / "system.toml"
    base = cfg.read_text()
    edge = '{target = "axis", mask = 1, bits = 8}'
    cases = [
        (edge, edge + ", " + edge),
        (edge, edge.replace("axis", "missing")),
        (edge, edge.replace("axis", "Axis")),
        (edge, edge.replace("axis", "watch")),
        (edge, edge.replace("axis", "handled")),
        (edge, edge.replace("axis", "raw")),
        ("mask = 1,", "mask = 0,"),
        ("bits = 2147483648", "bits = 0"),
        ('name = "audit", kind = "Event"', 'name = "audit", kind = "Event", links = ['+edge+']'),
        ('kind = "Semaphore"', 'kind = "Semaphore", links = ['+edge+']'),
        ('kind = "WaitSet"', 'kind = "WaitSet", links = ['+edge+']'),
        (edge, ", ".join(f'{{target = "axis", mask = {n}, bits = 1}}' for n in range(1,508))),
    ]
    for old, new in cases:
        assert old in base
        cfg.write_text(base.replace(old,new,1))
        error = run("validate", project,error="SS322")["diagnostic"]
        assert ".links" in error["field"] and error["line"] > 20 and error["column"] > 1, error
    cfg.write_text(base.replace("lto = false","lto = false\nlean = true"))
    test = run("test",project)
    assert "RESULT 0 FAULTS 0" in test["simulation"]
    out = project / ".ss/simulation"
    app, = json.loads((out/"image.json").read_bytes())["applications"]
    assert app["ipc_event_links"] == 7 and app["ipc_event_depth"] == 4
    proof = json.loads((out/"proof.json").read_bytes())
    assert proof["facts"]["EventLinks"] == proof["facts"]["EventOrder"] == 7
    assert proof["hardware_time_status"] == "UNKNOWN" and proof["implementation_refinement_status"] == "UNKNOWN"
    for name in ("evUnique","evSorted","evSnapshot","evRankBound","evNoSpontaneous"):
        assert "SS."+name in proof["transitive_axioms"]
    print("PASS",len(cases),"configuration rejections and",proof["theorems"],"audited theorems",flush=True)

    names = [out / ("firmware."+ext) for ext in ("elf","bin","hex")]
    saved = [name.read_bytes() for name in names]
    subprocess.run([VERIFIER,project,"simulation"],check=True,capture_output=True)
    for off in range(12):
        alter(out,saved[0],"ss_table_EVENT_LINKS",off)
        result = subprocess.run([VERIFIER,project,"simulation"],capture_output=True)
        assert result.returncode == 4 and b"event route mismatch" in result.stderr, result.stderr
    # Move the final command -> audit edge BEFORE the posts feeding command.
    # It remains a permutation of the expected local routes.
    alter(out,saved[0],"ss_table_EVENT_LINKS",0,exchange=(6*12,12))
    result = subprocess.run([VERIFIER,project,"simulation"],capture_output=True)
    assert result.returncode == 4 and b"event route order mismatch" in result.stderr, result.stderr
    for path, data in zip(names,saved):
        path.write_bytes(data)
    report = run("verify",project,"--simulation")
    assert report["lean_theorems"] == proof["theorems"] and report["verification"]["status"] == "PASS"
    print("PASS 12 field changes, a plausible but wrong route order, and certificate replay",flush=True)


def isolated(project):
    project.mkdir()
    shutil.copyfile(ROOT/"examples/events/hardware.toml",project/"hardware.toml")
    # Same local names in both domains. Object indices differ from event slots.
    cfg = """version=1
name="isolated"
mode="Standard"
[kernel]
tick_hz=1000
mpu=true
enforce_permissions=true
[build]
opt="s"
lto=false
[self_test]
expected_faults=0
"""
    for i, (app, entry) in enumerate((("first","First_Run"),("next","Next_Run"))):
        cfg += f"""[[apps]]
name="{app}"
sources=["{app}.c"]
flash_bytes=16384
ram_bytes=4096
threads=[{{entry="{entry}",priority={i+1},stack_bytes=1536}}]
ipc=[
 {{name="mail",kind="Queue",capacity=1}},
 {{name="ready",kind="Event"}},
 {{name="flag",kind="Event",links=[{{target="ready",mask=3,bits={1<<i}}}]}}
]
"""
        finish = "return;" if i == 0 else "ss_arch_simulation_end(0u);"
        (project / f"{app}.c").write_text(f"""#include "ss_config.h"
#include "ss_comm.h"
#include "ss_test.h"
void {entry}(void)
{{
    if (ss_comm_event_wait(SS_IPC_READY,3u,0u,0u) != SS_WOULD_BLOCK ||
        ss_comm_event_post({5-3*i}u,1u) != SS_DENIED ||
        ss_comm_event_post(SS_IPC_FLAG,1u) != SS_OK ||
        ss_comm_event_wait(SS_IPC_READY,{1<<i}u,SS_COMM_EVENT_CONSUME,0u) != SS_OK ||
        ss_comm_event_wait(SS_IPC_READY,3u,0u,0u) != SS_WOULD_BLOCK)
    {{
        ss_arch_simulation_end({i+1}u);
    }}
    {finish}
}}
""")
    (project/"system.toml").write_text(cfg)
    assert "RESULT 0 FAULTS 0" in run("test",project)["simulation"]
    run("verify",project,"--simulation")
    (project/"system.toml").write_text(cfg.replace('name="ready"', 'name="other"', 1))
    run("validate",project,error="SS322")
    print("PASS same local names, MPU, no WaitSet and cross-domain rejection",flush=True)


def longest(project):
    run("new",project,"events")
    cfg = project/"system.toml"
    base = cfg.read_text().split("sources =")[0].replace("lto = false","lto = true")
    start = """sources=["source.c"]
threads=[{entry="Long_Run",priority=2,stack_bytes=1536}]
ipc=[
{name="flag0",kind="Event"},
"""
    objects = [f'{{name="flag{i}",kind="Event",links=[{{target="flag{i-1}",mask=1,bits=1}}]}}'
               for i in range(1,256)]
    cfg.write_text(base + start + ",\n".join(objects) + "\n]\n")
    (project/"source.c").write_text("""#include "ss_config.h"
#include "ss_comm.h"
#include "ss_test.h"
void Long_Run(void)
{
    if (ss_comm_event_post(SS_IPC_FLAG255,1u) != SS_OK) { ss_arch_simulation_end(1u); }
    for (uint16_t i = 0; i < 256u; ++i)
    {
        if (ss_comm_event_wait(i,1u,SS_COMM_EVENT_CONSUME,0u) != SS_OK)
        {
            ss_arch_simulation_end(2u);
        }
    }
    ss_arch_simulation_end(0u);
}
""")
    assert "RESULT 0 FAULTS 0" in run("test",project)["simulation"]
    run("verify",project,"--simulation")
    app, = json.loads((project/".ss/simulation/image.json").read_bytes())["applications"]
    assert app["ipc_event_links"] == app["ipc_event_depth"] == 255
    print("PASS LTO, reverse declaration order, all 256 event slots and a 255-hop path",flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    with tempfile.TemporaryDirectory(prefix="SSRTOS static events ") as tmp:
        for case in (exercise,isolated,longest):
            case(Path(tmp)/case.__name__)
