"""Isolated F4-A/B only. Start from two verified images with no CAN peripheral."""
from pathlib import Path
import shutil
import time

import alpha_support as c
import bench_sites as sites
from alpha_support import require
import lab_links
import links

ROLES = {"can_request": "F4-A", "can_reply": "F4-B"}

CONTROL = """
ports = [
    { name = "epoch", direction = "Input", data_type = "u32", accepts = ["Queue"] },
    { name = "done", direction = "Output", data_type = "u32", accepts = ["Queue"] }
]

[[apps]]
name = "control"
sources = ["supervisor.c"]
ram_bytes = 8192
flash_bytes = 8192
recovery = "stop_app"
supervises = ["link"]
threads = [{ entry = "Supervisor_Run", priority = 5, stack_bytes = 4096 }]
ports = [
    { name = "cmd", direction = "Output", data_type = "u32", accepts = ["Queue"] },
    { name = "result", direction = "Input", data_type = "u32", accepts = ["Queue"] }
]

[[connections]]
from = "control.cmd"
to = "link.epoch"
channel = "Queue"
capacity = 2

[[connections]]
from = "link.done"
to = "control.result"
channel = "Queue"
capacity = 8
"""


def make(dest, role):
    require(role in ROLES, "unknown peer")
    lab_links.make(dest, role)
    for src in ("endpoint.c", "can_trial.h"):
        shutil.copyfile(c.HERE / "can" / src, dest / src)
    sys = dest / "system.toml"
    body = sys.read_text("ascii").replace("link_can_", "can_trial_")
    if role == "can_request":
        shutil.copyfile(c.HERE / "can" / "supervisor.c", dest / "supervisor.c")
        body += CONTROL
    links.write(sys, body)


def digest(epoch):
    value = 2166136261
    for i in range(1 + 2048*(epoch-1), 1 + 2048*epoch):
        response = i * 0x9e3779b9 & 0xffffffff ^ 0x1b74c52e
        value = (value ^ response) * 16777619 & 0xffffffff
    return value


def verify(rows):
    for i, role in enumerate(ROLES, 1):
        w = rows[role]["sample"]["words"]
        require(len(w) == 16 and w[:6] == [0x43414e54, i, 0, 4096, digest(1), digest(2)]
                and 1 <= w[8] <= 3 and w[10] == 6-2*i and w[11] == 3-i and
                w[12] <= w[13] < w[14] and w[15] == 0x43414e32, "failed CAN trial")
    a, b = (rows[role]["sample"]["words"] for role in ROLES)
    require(2 <= a[6] < 1200 and a[7] == 32 and b[6:8] == [0, 0] and a[8] == b[8],
            "missing offline, congestion or recovery evidence")
    return "PASS"


def execute(base, mapping, out):
    active = {}
    sites.validate(mapping)
    for role, label in ROLES.items():
        symbol, app = ("s_can_supervised", "control") if role == "can_request" else ("s_can_report", "link")
        ctx = sites.context(base / role, c.describe(make, role), "f407ve", symbol, 16, app)
        active[role] = sites.bind(ctx, label, mapping[label])
        sites.check_live(active[role])
    out.mkdir(exist_ok=False)
    rows = {}
    for role, ctx in active.items():
        p = sites.program(ctx)
        c.write_new(out / (role + "-program.json"), p)
        rows[role] = dict(program=p)
        print(role, "verified", p["elf"][:12], flush=True)
        time.sleep(1)
    time.sleep(17)
    for role, ctx in active.items():
        sample = sites.collect(ctx, rows[role]["program"])
        c.write_new(out / (role + ".json"), sample)
        print(role, sample["words"][2:15], flush=True)
        rows[role]["sample"] = sample
    print(verify(rows))
