"""Executable byte IPC, non-consuming WaitSets and independent image checks."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from editor import ROOT, run
from image_check import alter
from thumb import VERIFIER


def reject_inputs(project):
    config = project / "system.toml"
    source = config.read_text()
    members = 'members = ["request_packet", "request_bytes"]'
    wrong = [
        (members, "members = []"),
        (members, 'members = ["request_bytes","request_bytes"]'),
        (members, 'members = ["missing"]'),
        (members, 'members = ["REQUEST_BYTES"]'),
        (members, 'members = ["reply"]'),
        (members, 'members = ["request"]'),
        (members, members + ', capacity = 1'),
        ('kind = "Event"', 'kind = "Event", members = ["token"]'),
        ('kind = "Event"', 'kind = "Mutex"'),
        ('name = "go"', 'name = "MAIL"'),
        ('kind = "Stream"', 'kind = "Stream", initial = 1'),
        ('kind = "Stream"', 'kind = "Stream", recursive = true'),
        ('kind = "Stream"', 'kind = "Stream", overflow = "block"'),
        ('kind = "Message"', 'kind = "Message", overflow = "drop_oldest"'),
        ('capacity = 13', 'capacity = 2'),
        ('capacity = 7', 'capacity = 0'),
    ]
    for old, new in wrong:
        assert old in source
        config.write_text(source.replace(old, new))
        run("validate", project, error="SS322")
    config.write_text(source.replace("capacity = 13", "capacity = 65535"))
    run("validate", project, error="SS317")
    config.write_text(source)
    print(f"PASS {len(wrong)+1} object, policy and memory rejections", flush=True)


def reject_tables(project):
    out = project / ".ss/simulation"
    main = out / "firmware.elf"
    saved = {p: p.read_bytes() for p in (out / ("firmware." + ext) for ext in ("elf", "bin", "hex"))}
    expected = json.loads(subprocess.check_output([VERIFIER, project, "simulation"]))
    app = expected["applications"][0]
    assert (app["ipc_queue_payload"],app["ipc_byte_payload"],app["ipc_wait_sources"]) == (4,40,7)
    changes = [("ss_table_IPC", off, b"IPC descriptor mismatch")
               for off in [0, 1, 2, 3, 4, 8, 16+12, 32+8, 48+12, 80+12]]
    changes += [("ss_table_IPC_MEMBERS", off, b"IPC wait set source mismatch") for off in range(7)]
    for label, offset, reason in changes:
        alter(out, saved[main], label, offset)
        result = subprocess.run([VERIFIER, project, "simulation"], capture_output=True)
        assert result.returncode == 4 and reason in result.stderr, (label, offset, result.stderr)
    for path, data in saved.items():
        path.write_bytes(data)
    assert run("verify", project, "--simulation")["elf_sha256"] == expected["elf_sha256"]
    print(f"PASS {len(changes)} post-link descriptor and member changes rejected", flush=True)


PEER = """#include "ss_comm.h"
#include "ss_kernel.h"
#include "ss_test.h"
void Peer_Run(void)
{
    uint8_t data[1] = {0u};
    uint32_t ready;
    if (ss_comm_waitset_wait(222u, &ready, 1u) != SS_DENIED ||
        ss_comm_message_send_try(255u, data, 1u) != SS_DENIED ||
        ss_comm_message_send_try(256u, data, 1u) != SS_INVALID)
    {
        ss_arch_simulation_end(1u);
    }
    for (;;) { (void)ss_kernel_time_sleep(100u); }
}
"""

LOCAL = """#include "ss_config.h"
#include "ss_comm.h"
#include "ss_kernel.h"
#include "ss_test.h"
_Static_assert(SS_IPC_WAITING == 222u && SS_IPC_LAST == 255u, "global IDs");
static void Wait_Observe(uint32_t error)
{
    uint32_t bits = 0u;
    if (ss_comm_waitset_wait(SS_IPC_WAITING, &bits, 200u) != SS_OK ||
        bits != UINT32_C(0x80000000) ||
        ss_comm_event_post(SS_IPC_FLAG31, error) != SS_OK)
    {
        ss_arch_simulation_end(error);
    }
    for (;;) { (void)ss_kernel_time_sleep(100u); }
}
void First_Run(void) { Wait_Observe(2u); }
void Second_Run(void) { Wait_Observe(4u); }
void Local_Run(void)
{
    uint8_t data[256], copy[256];
    uint32_t ready = 0u, n = 0u;
    for (uint32_t i = 0; i < 256u; ++i) { data[i] = (uint8_t)i; }
    if (ss_comm_event_post(221u, 1u) != SS_DENIED ||
        ss_comm_message_send_try(SS_IPC_LAST, data, 256u) != SS_OK ||
        ss_comm_event_wait(SS_IPC_FLAG31, 6u, SS_COMM_EVENT_ALL, 200u) != SS_OK)
    {
        ss_arch_simulation_end(8u);
    }
    for (uint32_t i = 0; i < 31u; ++i)
    {
        if (ss_comm_event_post((SsId)(SS_IPC_FLAG0+i), 1u) != SS_OK) {ss_arch_simulation_end(9u);}
    }
    if (ss_comm_waitset_wait(SS_IPC_WAITING, &ready, 0u) != SS_OK || ready != UINT32_MAX ||
        ss_comm_message_receive_try(SS_IPC_LAST, copy, 255u, &n) != SS_OVERFLOW || n != 256u ||
        ss_comm_message_receive_try(SS_IPC_LAST, copy, 256u, &n) != SS_OK || n != 256u ||
        ss_comm_waitset_wait(SS_IPC_WAITING, &ready, 0u) != SS_OK || ready != UINT32_MAX/2u)
    {
        ss_arch_simulation_end(10u);
    }
    for (uint32_t i = 0; i < 256u; ++i)
    {
        if (copy[i] != (uint8_t)i) { ss_arch_simulation_end(11u); }
    }
    ss_arch_simulation_end(0u);
}
"""


def high_bit(project):
    project.mkdir()
    shutil.copyfile(ROOT / "examples/frames/hardware.toml", project / "hardware.toml")
    peer = [f'{{name="reserved{i}",kind="Event"}}' for i in range(222)]
    flags = [f'{{name="flag{i}",kind="Event"}}' for i in range(32)]
    names = [f"flag{i}" for i in range(31)] + ["last"]
    local = ['{name="waiting",kind="WaitSet",members='+json.dumps(names)+'}', *flags,
             '{name="last",kind="Message",capacity=258}']
    source = f"""version=1
name="mask"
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
name="peer"
sources=["peer.c"]
flash_bytes=16384
ram_bytes=8192
threads=[{{entry="Peer_Run",priority=0,stack_bytes=1024}}]
ipc=[{",".join(peer)}]
[[apps]]
name="local"
sources=["local.c"]
flash_bytes=16384
ram_bytes=16384
threads=[{{entry="First_Run",priority=1,stack_bytes=1024}},
         {{entry="Second_Run",priority=2,stack_bytes=1024}},
         {{entry="Local_Run",priority=3,stack_bytes=3072}}]
ipc=[{",".join(local)}]
"""
    config = project / "system.toml"
    (project / "peer.c").write_text(PEER)
    (project / "local.c").write_text(LOCAL)
    for malformed in [source.replace('"flag0", ', '"reserved1", '),
                      source.replace('"flag0", ', '"flag31", "flag0", '),
                      source.replace("ipc=[", 'ipc=[{name="extra",kind="Event"},', 1)]:
        assert malformed != source
        config.write_text(malformed)
        run("validate", project, error="SS322")
    config.write_text(source)
    assert "RESULT 0 FAULTS 0" in run("test",project)["simulation"]
    run("verify",project,"--simulation")
    print("PASS 2 MPU domains, 2 waiters, 256 objects, 32 bits, 256 B and 3 declaration rejections",flush=True)


def arbitration(project):
    """A committed direct delivery cannot also grant a readiness snapshot."""
    project.mkdir()
    shutil.copyfile(ROOT / "examples/frames/hardware.toml", project / "hardware.toml")
    (project / "system.toml").write_text("""version=1
name="arbitration"
mode="Standard"
[kernel]
tick_hz=1000
[build]
opt="s"
lto=true
[self_test]
expected_faults=0
[[apps]]
name="local"
sources=["arbitration.c"]
threads=[{entry="Observer_Run",priority=1,stack_bytes=1024},
         {entry="Direct_Run",priority=2,stack_bytes=1024},
         {entry="Source_Run",priority=3,stack_bytes=1024}]
ipc=[{name="incoming",kind="WaitSet",members=["sem","queue","event"]},
     {name="sem",kind="Semaphore",capacity=1},
     {name="queue",kind="Queue",capacity=1},
     {name="event",kind="Event"},
     {name="ack",kind="Semaphore",capacity=1}]
""")
    (project / "arbitration.c").write_text("""#include "ss_config.h"
#include "ss_comm.h"
#include "ss_kernel.h"
#include "ss_test.h"

void Observer_Run(void)
{
    uint32_t mask = 0u;
    if (ss_comm_waitset_wait(SS_IPC_INCOMING, &mask, 200u) != SS_OK || mask != 4u ||
        ss_comm_event_wait(SS_IPC_EVENT, 2u, SS_COMM_EVENT_CONSUME, 0u) != SS_OK ||
        ss_comm_waitset_wait(SS_IPC_INCOMING, &mask, 0u) != SS_WOULD_BLOCK || mask != 0u)
    {
        ss_arch_simulation_end(1u);
    }
    ss_arch_simulation_end(0u);
}

void Direct_Run(void)
{
    uint32_t value;
    if (ss_comm_semaphore_take(SS_IPC_SEM, 100u) != SS_OK ||
        ss_comm_queue_receive(SS_IPC_QUEUE, &value, 100u) != SS_OK || value != 19u ||
        ss_comm_event_wait(SS_IPC_EVENT, 1u, SS_COMM_EVENT_CONSUME, 100u) != SS_OK ||
        ss_comm_semaphore_give(SS_IPC_ACK) != SS_OK)
    {
        ss_arch_simulation_end(2u);
    }
    for (;;) { (void)ss_kernel_time_sleep(100u); }
}

void Source_Run(void)
{
    if (ss_comm_semaphore_give(SS_IPC_SEM) != SS_OK ||
        ss_comm_queue_send(SS_IPC_QUEUE, 19u, 0u) != SS_OK ||
        ss_comm_event_post(SS_IPC_EVENT, 1u) != SS_OK ||
        ss_comm_semaphore_take(SS_IPC_ACK, 100u) != SS_OK ||
        ss_comm_event_post(SS_IPC_EVENT, 2u) != SS_OK)
    {
        ss_arch_simulation_end(4u);
    }
    for (;;) { (void)ss_kernel_time_sleep(100u); }
}
""")
    assert "RESULT 0 FAULTS 0" in run("test", project)["simulation"]
    run("verify", project, "--simulation")
    print("PASS semaphore and queue handoffs, event consumption precede WaitSet notifications", flush=True)


def recovery(project):
    run("new", project, "protected_recovery")
    conf = project / "system.toml"
    conf.write_text(conf.read_text().replace('    { name = "commit",', """
    { name = "frame", kind = "Message", capacity = 3 },
    { name = "stream", kind = "Stream", capacity = 1 },
    { name = "inputs", kind = "WaitSet", members = ["stream","frame","items"] },
    { name = "commit","""))
    test = project / "recorder.c"
    test.write_text(test.read_text().replace("pending = ++sequence;", """
        uint8_t data = 9u;
        uint32_t ready, n;
        if (ss_comm_waitset_wait(SS_IPC_INPUTS, &ready, 0u) != SS_WOULD_BLOCK || ready != 0u ||
            ss_comm_stream_write_try(SS_IPC_STREAM, &data, 1u, &n) != SS_OK || n != 1u ||
            ss_comm_message_send_try(SS_IPC_FRAME, &data, 1u) != SS_OK ||
            ss_comm_waitset_wait(SS_IPC_INPUTS, &ready, 0u) != SS_OK || ready != 3u)
        {
            ss_arch_simulation_end(8u);
        }
        pending = ++sequence;"""))
    report = run("test",project,"--protected-dev")
    assert "RESULT 0 FAULTS 3" in report["simulation"] and report["lean_theorems"] > 0
    verified = run("verify",project,"--simulation","--protected-dev")
    assert not verified["verified_protected"]
    print("PASS three faults with occupied byte rings, restart and stop in Protected development",flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    with tempfile.TemporaryDirectory(prefix="SSRTOS byte IPC ") as home:
        example = Path(home) / "frames"
        run("new", example, "frames")
        reject_inputs(example)
        run("test", example)
        reject_tables(example)
        arbitration(Path(home) / "arbitration")
        high_bit(Path(home) / "mask")
        recovery(Path(home) / "guard")
