"""Multi-instance host, configuration and optional simulation gates."""
from pathlib import Path
import subprocess
import sys
import tempfile

import alpha_support as c
from dual import make

sys.path.insert(0, str(c.ROOT / "tests/host"))
from editor import run
from service_io import GRANT, MOCK_SPI

HOST_BINDINGS = """
#ifndef __SS_SERVICES_H
#define __SS_SERVICES_H
#include "ss_store.h"
#define SS_STORAGE_BUFFER_BYTES 512u
#define SS_STORAGE_ROUTE_COUNT 2u
#define SS_STORAGE_CLIENT_COUNT 2u
#define SS_STORAGE_WORKERS_INIT { { .server = { .link = {0u, 1u, 8u, 1u} } }, \
    { .server = { .link = {2u, 3u, 8u, 1u} } } }
#define SS_STORAGE_ROUTES_INIT { { {4u, SS_DIAGNOSTIC_FAULT}, 1u, 2u, 0u }, \\
    { {5u, SS_DIAGNOSTIC_LOG}, 0u, 1u, 4u } }
#define SS_STORAGE_TIMEOUT_TICKS 8u
#endif
"""


def host(tmp):
    sdk = c.ROOT / "sdk/c"
    (tmp / "ss_services.h").write_text(HOST_BINDINGS, "ascii", newline="\n")
    for opt in ("0", "2"):
        binary = tmp / ("storage" + opt + ".exe")
        subprocess.run(["gcc", "-std=c11", "-O" + opt, "-Wextra", "-Wall", "-Werror",
                        "-Wconversion", "-Wpedantic", "-I", tmp, "-I", sdk / "include",
                        c.HERE / "storage.c", sdk / "src/ss_storage.c", sdk / "src/ss_store.c",
                        sdk / "src/ss_diagnostics.c", "-o", binary], check=True, timeout=30)
        for args in ([], ["clients"], ["counters"]):
            subprocess.run([binary, *args], check=True, timeout=15)


def negatives(project):
    make(project)
    hw = project / "hardware.toml"
    sysfile = project / "system.toml"
    initial = sysfile.read_text("utf8")
    run("validate", project)
    cases = [
        ('name = "samples"', 'name = "JOURNAL"'),
        ('owner = "audit"', 'owner = "card"'),
        ('owner = "card"', 'owner = "unknown"'),
        ('file = 1', 'file = 0'),
        ('source = "control.fault"', 'source = "control.log"'),
        ('kind = "Log"', 'kind = "Fault"'),
        ('slots = 16', 'slots = 0'),
        ('slots = 8', 'slots = 67108864'),
        ('buffer_bytes = 1024', 'buffer_bytes = 63'),
        ('buffer_bytes = 1536', 'buffer_bytes = 12000'),
        ('timeout_ticks = 180', 'timeout_ticks = 0'),
        ('timeout_ticks = 240', 'timeout_ticks = 2147483648'),
        ('timeout_ticks = 180', 'timeout_ticks = 179'),
        ('filesystem = "Raw"', 'filesystem = "LittleFs"'),
        ('filesystem = "Raw"', 'filesystem = "FatFs"'),
        ('backend = "Ram"', 'backend = "Rom"'),
        ('rt_class = "SoftRt"', 'rt_class = "HardRt"'),
        ('recovery = "stop_app"\nthreads = [\n    { entry = "Card_Run"',
         'recovery = "resume"\nthreads = [\n    { entry = "Card_Run"'),
        ('app = "control", request', 'app = "audit", request'),
        ('response = "card.response"', 'response = "control.request"'),
    ]
    for old, new in cases:
        c.require(old in initial, "fixture drift: " + old)
        sysfile.write_text(initial.replace(old, new, 1), "utf8")
        run("validate", project, error="SS328")
    hw.write_text(hw.read_text("utf8") + MOCK_SPI, "utf8")
    spi = initial.replace('backend = "Ram"', 'backend = "Device"\ndevice = "archive"', 1)
    spi = spi.replace('sources = ["card.c"]', GRANT + 'sources = ["card.c"]')
    sysfile.write_text(spi, "utf8")
    run("validate", project)
    for value, code in zip([
        spi.replace("exclusive = true", "exclusive = false"),
        spi.replace('backend = "Ram"', 'backend = "Device"\ndevice = "sensor"'),
        spi.replace('rights = ["read", "write"]', 'rights = ["read"]'),
    ], ("SS328", "SS328", "SS316"), strict=True):
        sysfile.write_text(value, "utf8")
        run("validate", project, error=code)
    print("PASS RAM pair, SPI owner and", len(cases) + 3, "rejected plans")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with tempfile.TemporaryDirectory(prefix="ss-store-") as raw:
        temp = Path(raw)
        host(temp)
        negatives(temp / "fixture")
