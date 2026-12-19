"""Static pools, app ownership, restart and ELF reservations. No probes."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from editor import ROOT, run
from image_check import alter
from thumb import VERIFIER


def run_case(project, dev=False):
    flags = ["--protected-dev"] if dev else []
    response = run("test", project, *flags)
    assert "RESULT 0 FAULTS " in response["simulation"], response
    report = run("verify", project, "--simulation", *flags)
    assert report["image"] == "IMAGE_CONSISTENT" and not report["verified_protected"]
    if dev:
        assert report["lean_theorems"] > 0 and response["status"] == "PROTECTED_DEV_UNVERIFIED"
    return json.loads((project / ".ss/simulation/image.json").read_bytes())


def validation(project):
    run("new", project, "blocks")
    cfg = project / "system.toml"
    data = cfg.read_text()
    invalid = [
        ("capacity = 3", "capacity = 0"),
        ("block_bytes = 64", "block_bytes = 0"),
        ("block_bytes = 64", "block_bytes = 6"),
        ("block_bytes = 16", "block_bytes = 1028"),
        (", block_bytes = 64", ""),
        ("block_bytes = 16", "block_bytes = 16, initial = 1"),
        ("block_bytes = 16", 'block_bytes = 16, overflow = "block"'),
        ("block_bytes = 16", "block_bytes = 16, ceiling = 3"),
        ("block_bytes = 16", 'block_bytes = 16, members = ["samples"]'),
        ('kind = "WaitSet"', 'kind = "WaitSet", block_bytes = 4'),
        ("capacity = 1, block_bytes = 16", "capacity = 254, block_bytes = 4"),
    ]
    for old, new in invalid:
        assert old in data
        cfg.write_text(data.replace(old, new))
        run("validate", project, error="SS322")
    cfg.write_text(data.replace("Transform_Run", "SOURCE_RUN"))
    run("validate", project, error="SS312")
    cfg.write_text(data.replace("ram_bytes = 8192", "ram_bytes = 4096"))
    run("validate", project, error="SS314")
    cfg.write_text(data.replace("lto = false", "lto = false\nlean = true"))
    image = run_case(project)
    app, = image["applications"]
    assert app["ipc_pool_payload"] == 208 and app["private_data_bss"] == 240
    assert app["partition"]["ram"] <= app["ipc_pool_base"] < min(app["partition"]["stacks"]) - 207
    out = project / ".ss/simulation"
    proof = json.loads((out/"proof.json").read_bytes())
    assert proof["facts"]["BlockSlots"] == 2 and proof["facts"]["WaitMembers"] == 2
    assert proof["facts"]["PrivateBlocks"] == 1 and proof["facts"]["PartitionCapacity"] == 1
    deps = proof["transitive_axioms"]
    assert not proof["user_stack_usage_proven"] and len(proof["mpu_stacks"]) == 2
    for i, row in enumerate(proof["mpu_stacks"]):
        assert row["app"] == 0 and row["thread"] == i and row["fp"]
        assert row["guard_bytes"] == 32 and row["max_context_bytes"] == 208
        assert row["low"] == app["partition"]["stacks"][i]
        assert row["max_user_bytes"] + 240 == row["high"] - row["low"]
        assert f"SS.cfgMpuStack{i}" in deps and "SS.ctxTwoStacks" in deps
    for lemma in ("leaseOldTokenNeverReturns", "leaseWordCarry", "leaseReceiveSafe",
                  "leaseRevokeSafe", "waitMaskBit", "frameReadExact"):
        assert "SS." + lemma in deps
    assert not proof["implementation_refinement_proven"] and not proof["hardware_time_proven"]
    print("PASS",proof["theorems"],"audited ownership, transfer and project theorems",flush=True)
    elf = out / "firmware.elf"
    saved = {p: p.read_bytes() for p in (out / ("firmware." + e) for e in ("elf","bin","hex"))}
    corruptions = [("ss_table_POOL_BASE", off, b"block pool base") for off in range(4)]
    corruptions += [("ss_table_IPC", off, b"IPC descriptor") for off in (16,19,20,24,28,35,36,40,44)]
    for label, offset, why in corruptions:
        alter(out, saved[elf], label, offset)
        result = subprocess.run([VERIFIER, project, "simulation"], capture_output=True)
        assert result.returncode == 4 and why in result.stderr, result.stderr
    for path, raw in saved.items():
        path.write_bytes(raw)
    assert run("verify", project, "--simulation")["elf_sha256"] == image["elf_sha256"]
    print("PASS 13 configuration and 13 block metadata rejections, verified MPU reservation",flush=True)


def create(project, system, sources):
    project.mkdir()
    shutil.copyfile(ROOT / "examples/blocks/hardware.toml", project / "hardware.toml")
    (project / "system.toml").write_text(system)
    for name, text in sources.items():
        (project / name).write_text(text)


def domains(project):
    cfg = """version=1
name="domains"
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
[[apps]]
name="sender"
sources=["source.c"]
flash_bytes=16384
ram_bytes=8192
threads=[{entry="First_Run",priority=1,stack_bytes=1536},
         {entry="Check_Run",priority=3,stack_bytes=1536}]
ipc=[{name="pool",kind="Pool",capacity=2,block_bytes=4}]
[[apps]]
name="receiver"
sources=["peer.c"]
flash_bytes=16384
ram_bytes=8192
threads=[{entry="Peer_Run",priority=2,stack_bytes=1536}]
ipc=[{name="pool",kind="Pool",capacity=1,block_bytes=1024}]
"""
    source = """#include "ss_config.h"
#include "ss_comm.h"
#include "ss_test.h"
#include "ss_kernel.h"
void First_Run(void)
{
    SsBlockHandle a,b;
    SsBlockView data;
    if (ss_comm_pool_acquire_try(1u, &a) != SS_DENIED ||
        ss_comm_pool_acquire_try(SS_IPC_POOL,&a) != SS_OK ||
        ss_comm_pool_view(SS_IPC_POOL,&a,(SsBlockView *)(void *)&a) != SS_DENIED ||
        ss_comm_pool_view(SS_IPC_POOL,&a,&data) != SS_OK ||
        ss_comm_pool_send_try(SS_IPC_POOL,&a,2u) != SS_DENIED ||
        ss_comm_pool_acquire_try(SS_IPC_POOL,&b) != SS_OK ||
        ss_comm_pool_send_try(SS_IPC_POOL,&b,SS_THREAD_FIRST_RUN) != SS_OK)
    {
        ss_arch_simulation_end(1u);
    }
    data.data[3]=9u;
    /* Returning revokes one owned block and one pending delivery. */
}

void Check_Run(void)
{
    SsBlockHandle a,b;
    SsBlockView view;
    if (ss_comm_pool_acquire_try(SS_IPC_POOL,&a) != SS_OK || a.generation_lo != 2u ||
        ss_comm_pool_send_try(SS_IPC_POOL,&a,SS_THREAD_FIRST_RUN) != SS_STATE ||
        ss_comm_pool_acquire_try(SS_IPC_POOL,&b) != SS_OK || b.generation_lo != 3u ||
        ss_comm_pool_view(SS_IPC_POOL,&a,&view) != SS_OK || view.data[3] != 0u ||
        ss_comm_pool_release(SS_IPC_POOL,&a) != SS_OK ||
        ss_comm_pool_release(SS_IPC_POOL,&b) != SS_OK)
    {
        ss_arch_simulation_end(2u);
    }
    ss_arch_simulation_end(0u);
}
"""
    peer = """#include "ss_config.h"
#include "ss_comm.h"
#include "ss_test.h"
#include "ss_kernel.h"
_Static_assert(SS_THREAD_PEER_RUN == 2u && SS_IPC_POOL == 1u, "domain indices");
void Peer_Run(void)
{
    SsBlockHandle lease;
    SsBlockView view;
    if (ss_comm_pool_acquire_try(0u,&lease) != SS_DENIED ||
        ss_comm_pool_acquire_try(SS_IPC_POOL,&lease) != SS_OK || lease.slot != 2u ||
        ss_comm_pool_view(SS_IPC_POOL,&lease,&view) != SS_OK || view.len != 1024u ||
        ss_comm_pool_send_try(SS_IPC_POOL,&lease,1u) != SS_DENIED)
    {
        ss_arch_simulation_end(3u);
    }
    for (uint32_t i=0; i<view.len; ++i) { view.data[i]=(uint8_t)i; }
    for (;;) { (void)ss_kernel_time_sleep(200u); }
}
"""
    create(project, cfg, {"source.c":source, "peer.c":peer})
    for layout in ["mpu", "lto", "lifecycle"]:
        script = cfg
        if layout != "mpu":
            script = cfg.replace("mpu=true","mpu=false").replace("enforce_permissions=true","enforce_permissions=false")
        if layout == "lto":
            script=script.replace("lto=false","lto=true")
        if layout == "lifecycle":
            script = script.replace('name="receiver"', 'name="receiver"\nsupervises=["sender"]')
        (project / "system.toml").write_text(script)
        a,b=run_case(project)["applications"]
        assert (a["ipc_pool_payload"],b["ipc_pool_payload"])==(8,1024)
        assert abs(b["ipc_pool_base"]-a["ipc_pool_base"])>=8
        if layout=="mpu":
            assert abs(b["ipc_pool_base"]-a["ipc_pool_base"])>=8192
        else:
            assert b["ipc_pool_base"]==a["ipc_pool_base"]+8
        print("PASS",layout,"private pools, same local name, cross-domain denial and exit reclamation",flush=True)


def dynamic(project):
    cfg="""version=1
name="workers"
mode="Standard"
[kernel]
tick_hz=1000
[build]
opt="s"
lto=false
[self_test]
expected_faults=0
[[apps]]
name="process"
sources=["worker.c"]
threads=[{entry="Process_Run",priority=9,stack_bytes=1536}]
ipc=[{name="pool",kind="Pool",capacity=2,block_bytes=12}]
[apps.dynamic]
heap_bytes=0
objects=0
threads=1
entries=["Worker_Return","Worker_Park"]
stack_bytes=1536
total_bytes=2048
"""
    worker="""#include "ss_config.h"
#include "ss_comm.h"
#include "ss_kernel.h"
#include "ss_dynamic.h"
#include "ss_test.h"
void Worker_Return(void)
{
    SsBlockHandle a,b;
    if (ss_comm_pool_acquire_try(SS_IPC_POOL,&a) != SS_OK ||
        ss_comm_pool_acquire_try(SS_IPC_POOL,&b) != SS_OK ||
        ss_comm_pool_send_try(SS_IPC_POOL,&b,ss_kernel_thread_id()) != SS_OK)
    {
        ss_arch_simulation_end(1u);
    }
}
void Worker_Park(void)
{
    Worker_Return();
    for (;;) { (void)ss_kernel_time_sleep(200u); }
}
void Process_Run(void)
{
    uint32_t last=0;
    for (unsigned i=0; i<64u; ++i)
    {
        SsTicket worker;
        SsBlockHandle a,b;
        if (ss_kernel_thread_create((SsId)(i%2u),2u,&worker) != SS_OK ||
            ss_kernel_thread_destroy(worker) != ((i%2u)==0u?SS_STALE:SS_OK) ||
            ss_comm_pool_acquire_try(SS_IPC_POOL,&a) != SS_OK ||
            ss_comm_pool_acquire_try(SS_IPC_POOL,&b) != SS_OK ||
            a.generation_lo != last+2u ||
            ss_comm_pool_release(SS_IPC_POOL,&a) != SS_OK ||
            ss_comm_pool_release(SS_IPC_POOL,&b) != SS_OK)
        {
            ss_arch_simulation_end(2u);
        }
        last=a.generation_lo;
    }
    ss_arch_simulation_end(0u);
}
"""
    create(project,cfg,{"worker.c":worker})
    run_case(project)
    print("PASS 32 returns and 32 forced destructions with held and pending blocks",flush=True)

def recovery(project):
    run("new", project, "protected_recovery")
    cfg = project / "system.toml"
    cfg.write_text(cfg.read_text().replace('    { name = "commit",','''
    { name = "pool", kind = "Pool", capacity = 2, block_bytes = 16 },
    { name = "commit",'''))
    src = project / "recorder.c"
    src.write_text(src.read_text().replace("pending = ++sequence;", """
        SsBlockHandle a,b;
        if (ss_comm_pool_receive_try(SS_IPC_POOL,&a) != SS_EMPTY ||
            ss_comm_pool_acquire_try(SS_IPC_POOL,&a) != SS_OK ||
            ss_comm_pool_acquire_try(SS_IPC_POOL,&b) != SS_OK ||
            ss_comm_pool_send_try(SS_IPC_POOL,&b,SS_THREAD_RECORDER_RUN) != SS_OK)
        {
            ss_arch_simulation_end(7u);
        }
        pending = ++sequence;"""))
    run_case(project,True)
    print("PASS Protected development restart with held and pending blocks, three faults",flush=True)


def restart_job(project):
    shutil.copytree(ROOT/"tests/simulation/timing",project,ignore=shutil.ignore_patterns(".ss"))
    cfg=project/"system.toml"
    cfg.write_text(cfg.read_text().replace('name = "job"\n', '''name = "job"
ipc=[{name="pool",kind="Pool",capacity=2,block_bytes=8}]
'''))
    src=project/"job.c"
    src.write_text('#include "ss_comm.h"\n#include "ss_test.h"\n'+src.read_text().replace("    SsDelivery report;", """
    SsBlockHandle a,b;
    if (ss_comm_pool_receive_try(SS_IPC_POOL,&a) != SS_EMPTY ||
        ss_comm_pool_acquire_try(SS_IPC_POOL,&a) != SS_OK ||
        a.generation_lo != count+1u ||
        ss_comm_pool_acquire_try(SS_IPC_POOL,&b) != SS_OK ||
        ss_comm_pool_send_try(SS_IPC_POOL,&b,SS_THREAD_JOB_MAIN) != SS_OK)
    {
        ss_arch_simulation_end(9u);
    }
    SsDelivery report;"""))
    run_case(project,True)
    print("PASS budget-driven job restart preserved data, reclaimed blocks and advanced generations",flush=True)


if __name__ == "__main__":
    cases=(validation,domains,dynamic,recovery,restart_job)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",nargs="*")
    args=parser.parse_args()
    if not __debug__ or not set(args.case).issubset({c.__name__ for c in cases}):
        raise SystemExit("Enable assertions and choose a valid test")
    with tempfile.TemporaryDirectory(prefix="SSRTOS blocks ") as home:
        for case in cases:
            if not args.case or case.__name__ in args.case:
                case(Path(home)/case.__name__)
