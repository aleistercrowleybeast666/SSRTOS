"""Check high-bit delivery, partial fanout and immediate preemption on ARM."""
from pathlib import Path
import shutil
import tempfile

from editor import ROOT, run


def endpoint(name, direction):
    return f'{{ name="{name}", direction="{direction}", data_type="u32", accepts=["Queue"] }}'


def config(mpu):
    spare = [f"spare{i}" for i in range(27)]
    incoming = spare + ["full", "inputa", "inputb"]
    receivers = [endpoint(name, "Input") for name in incoming]
    receivers += [endpoint(name, "Output") for name in ("acka", "ackb")]
    senders = [endpoint(name, "Output") for name in ("request", "unused")]
    senders += [endpoint(name, "Input") for name in ("replya", "replyb")]
    memory = "flash_bytes=8192\nram_bytes=8192" if mpu else ""
    body = f"""version=1
name="preempt"
mode="Standard"
[kernel]
tick_hz=1000
mpu={str(mpu).lower()}
enforce_permissions=true
[build]
opt="s"
lto=false
[self_test]
expected_faults=0

[[apps]]
name="readers"
sources=["port_readers.c"]
supervises=["sender"]
{memory}
threads=[
  {{entry="Reader_WaitUnrelated",priority=1,stack_bytes=1536}},
  {{entry="Reader_RunFirst",priority=2,stack_bytes=1536}},
  {{entry="Reader_RunSecond",priority=3,stack_bytes=1536}},
  {{entry="Reader_WaitSameRoute",priority=4,stack_bytes=1536}},
  {{entry="Supervisor_StopSender",priority=9,stack_bytes=1536}}]
ports=[{",".join(receivers)}]

[[apps]]
name="sender"
sources=["port_sender.c"]
{memory}
threads=[{{entry="Sender_Run",priority=6,stack_bytes=1536}}]
ports=[{",".join(senders)}]

[[topics]]
name="requests"
source="sender.request"
"""
    routes = [("readers.acka", "sender.replya"), ("readers.ackb", "sender.replyb")]
    routes += [("sender.unused", "readers."+name) for name in spare]
    routes += [("@requests", "readers."+name) for name in incoming[-3:]]
    assert len(routes) == 32
    for source, target in routes:
        body += f"""
[[connections]]
from="{source}"
to="{target}"
channel="Queue"
capacity=1
overflow="reject"
"""
    return body


def main():
    with tempfile.TemporaryDirectory(prefix="ss-ports-") as tmp:
        project = Path(tmp)
        shutil.copyfile(ROOT/"examples/control_loop/hardware.toml", project/"hardware.toml")
        for file in ["port_sender.c", "port_readers.c"]:
            shutil.copyfile(ROOT/"tests/host/fixtures"/file, project/file)
        for mpu in [False, True]:
            (project/"system.toml").write_text(config(mpu), encoding="ascii", newline="\n")
            result = run("test", project)
            log = result["simulation"]
            assert "RESULT 0 FAULTS 0" in log
            assert all(f"THREAD {i} pc=" in log for i in range(6))
            run("verify", project, "--simulation")
            print("PASS 64 sends, 63 partial deliveries, 128 immediate replies and 4 cancellations, MPU", mpu, flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    main()
