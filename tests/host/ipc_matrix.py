"""Exercise every nonempty subset of the four optional static IPC families."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from editor import ROOT, run

FAMILIES = [
    ("Semaphore", ", capacity=1", ["semaphore_take", "semaphore_give"],
     "ss_comm_semaphore_give(SS_IPC_GATE) != SS_OK || ss_comm_semaphore_take(SS_IPC_GATE, 0u) != SS_OK"),
    ("Mutex", "", ["mutex_lock", "mutex_unlock", "mutex_repair"],
     "ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_OK || ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_OK"),
    ("Queue", ", capacity=2", ["queue_send", "queue_receive"],
     "ss_comm_queue_send(SS_IPC_ITEMS, 63u, 0u) != SS_OK || "
     "ss_comm_queue_receive(SS_IPC_ITEMS, &value, 0u) != SS_OK || value != 63u"),
    ("Event", "", ["event_post", "event_wait", "event_clear"],
     "ss_comm_event_post(SS_IPC_READY, 1u) != SS_OK || "
     "ss_comm_event_wait(SS_IPC_READY, 1u, SS_COMM_EVENT_CONSUME, 0u) != SS_OK"),
]
IDS = ["gate", "guard", "items", "ready"]


def check(folder):
    shutil.copyfile(ROOT / "examples/minimal/hardware.toml", folder / "hardware.toml")
    for mask in range(1, 16):
        descriptors, statements = [], []
        for i, (kind, extra, _, condition) in enumerate(FAMILIES):
            if mask & (1 << i):
                descriptors.append(f'{{name="{IDS[i]}",kind="{kind}"{extra}}}')
                if kind == "Queue":
                    statements.append("    uint32_t value;")
                statements.append(f"    if ({condition}) {{ ss_arch_simulation_end({i + 1}u); }}")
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
        for i, (_, _, calls, _) in enumerate(FAMILIES):
            for symbol in calls:
                assert ("ss_comm_" + symbol in symbols) == bool(mask & (1 << i)), (mask, symbol)
        layout = json.loads((out / "image.json").read_bytes())["ram"]["compiler_layout"]
        assert layout["ipc"] and not (layout["notifications"] or layout["dynamic_metadata"] or layout["services"])
        print(f"PASS IPC {mask:04b} {tested['flash_programmed']} B / {layout['ipc']} B objects", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss ipc choices ") as name:
        check(Path(name))
