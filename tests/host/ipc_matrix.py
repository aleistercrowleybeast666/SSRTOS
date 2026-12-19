"""Trim individual static IPC families and check all legal combinations."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from editor import ROOT, run

# Kind, fields, expected symbols, exercise before and after a readiness snapshot.
FAMILIES = [
    ("gate","Semaphore",", capacity=1", ["semaphore_take","semaphore_give"],
     "ss_comm_semaphore_give(SS_IPC_GATE) != SS_OK",
     "ss_comm_semaphore_take(SS_IPC_GATE, 0u) != SS_OK"),
    ("guard","Mutex","", ["mutex_lock","mutex_unlock","mutex_repair"],
     "ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_OK",
     "ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_OK"),
    ("items","Queue",", capacity=2", ["queue_send","queue_receive"],
     "ss_comm_queue_send(SS_IPC_ITEMS, 63u, 0u) != SS_OK",
     "ss_comm_queue_receive(SS_IPC_ITEMS, &value, 0u) != SS_OK || value != 63u"),
    ("ready","Event","", ["event_post","event_wait","event_clear"],
     "ss_comm_event_post(SS_IPC_READY, 1u) != SS_OK",
     "ss_comm_event_wait(SS_IPC_READY, 1u, SS_COMM_EVENT_CONSUME, 0u) != SS_OK"),
    ("ring","Stream",", capacity=2", ["stream_write_try","stream_read_try"],
     "ss_comm_stream_write_try(SS_IPC_RING, data, 3u, &n) != SS_OK || n != 2u",
     "ss_comm_stream_read_try(SS_IPC_RING, out, 3u, &n) != SS_OK || n != 2u || out[1] != 7u"),
    ("frame","Message",", capacity=5", ["message_send_try","message_receive_try"],
     "ss_comm_message_send_try(SS_IPC_FRAME, data, 3u) != SS_OK",
     "ss_comm_message_receive_try(SS_IPC_FRAME, out, 3u, &n) != SS_OK || n != 3u || out[2] != 9u"),
]
SET = 64


def check(folder, masks):
    shutil.copyfile(ROOT / "examples/minimal/hardware.toml", folder / "hardware.toml")
    for mask in masks:
        descriptors, members, statements = [], [], []
        if mask & 4:
            statements.append("    uint32_t value;")
        if mask & 48:
            statements.extend(["    uint8_t data[3]={5u,7u,9u}, out[3]={0};","    uint32_t n;"])
        if mask & SET:
            statements.append("    uint32_t bits;")
        for i, (name, kind, extra, _, post, consume) in enumerate(FAMILIES):
            if not mask & (1 << i):
                continue
            descriptors.append(f'{{name="{name}",kind="{kind}"{extra}}}')
            statements.append(f"    if ({post}) {{ ss_arch_simulation_end({i+1}u); }}")
            if mask & SET and kind != "Mutex":
                bit = 1 << len(members)
                members.append(name)
                statements.append("    if (ss_comm_waitset_wait(SS_IPC_SET,&bits,0u)!=SS_OK || "
                                  f"bits!={bit}u) {{ss_arch_simulation_end({i+11}u);}}")
            statements.append(f"    if ({consume}) {{ ss_arch_simulation_end({i+21}u); }}")
        if mask & SET:
            assert members
            descriptors.insert(0, '{name="set",kind="WaitSet",members='+json.dumps(members)+'}')
            statements.append("    if (ss_comm_waitset_wait(SS_IPC_SET,&bits,0u)!=SS_WOULD_BLOCK || "
                              "bits!=0u) {ss_arch_simulation_end(31u);}")
        settings = f"""version=1
name="ipc_matrix"
mode="Standard"
[kernel]
tick_hz=1000
[build]
opt="s"
lto=true
[self_test]
expected_faults=0
[[apps]]
name="test"
sources=["exercise.c"]
threads=[{{entry="Check_Run",stack_bytes=1536,priority=1}}]
ipc=[{','.join(descriptors)}]
"""
        (folder / "system.toml").write_text(settings)
        (folder / "exercise.c").write_text(
            '#include "ss_config.h"\n#include "ss_comm.h"\n#include "ss_test.h"\n'
            'void Check_Run(void)\n{\n' + "\n".join(statements) + '\n    ss_arch_simulation_end(0u);\n}\n')
        tested = run("test", folder)
        assert "RESULT 0 FAULTS 0" in tested["simulation"]
        out = folder / ".ss/simulation"
        nm = subprocess.check_output(["arm-none-eabi-nm", out / "firmware.elf"], text=True)
        symbols = {line.split()[-1] for line in nm.splitlines() if line.strip()}
        for i, (_, _, _, calls, _, _) in enumerate(FAMILIES):
            for symbol in calls:
                assert ("ss_comm_" + symbol in symbols) == bool(mask & (1 << i)), (mask, symbol)
        assert ("ss_comm_waitset_wait" in symbols) == bool(mask & SET)
        assert ("ss_table_IPC_MEMBERS" in symbols) == bool(mask & SET)
        info = json.loads((out / "image.json").read_bytes())
        layout = info["ram"]["compiler_layout"]
        assert layout["ipc"] and not (layout["notifications"] or layout["dynamic_metadata"] or layout["services"])
        app=info["applications"][0]
        assert app["ipc_byte_payload"] == (2 if mask&16 else 0)+(5 if mask&32 else 0)
        assert app["ipc_wait_sources"] == len(members)
        print(f"PASS IPC {mask:07b} {tested['flash_programmed']} B / {layout['ipc']} B objects", flush=True)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all",action="store_true")
    parser.add_argument("masks",nargs="*",type=int)
    args=parser.parse_args()
    # WaitSet alone, or only with mutexes, has no readable source.
    valid=[m for m in range(1,128) if m not in (64,66)]
    defaults=[*range(1,16),16,32,48,63,65,68,72,80,96,112,127]
    if not __debug__ or not set(args.masks).issubset(valid):
        raise SystemExit("Invalid mask or disabled assertions")
    with tempfile.TemporaryDirectory(prefix="ss ipc choices ") as name:
        check(Path(name), args.masks or (valid if args.all else defaults))
