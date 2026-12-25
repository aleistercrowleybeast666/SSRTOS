"""Guard the generated write example without programming an actual device."""
from pathlib import Path
import subprocess
import tempfile

import alpha_support as c
from alpha_support import require
import media

ORIGINAL = "deed6010a687a7682b09e21f7449a0dac6c2e19efd3d86563b0e87a53099f3bc"
RECORD = c.RECORDS / "pair-guard.json"
GUARD = "445623b0cd5e30f072ee5992343e34b280dc9cd8dd08b0c52930a726e9628902"


def inputs():
    return {k: c.digest(c.ROOT / k) for k in ("scripts/dual_media.py", "tests/alpha/pair_guard.c",
            "tests/alpha/pair.py", "tests/alpha/storage.c", "examples/dual_storage/control.c",
            "examples/dual_storage/audit.c")}


def active():
    """Reconstruct the Alpha 26 record for baseline comparison, not a current SDK approval."""
    initial = c.RECORDS / "media-builds.json"
    update = c.read(RECORD)
    # The recorded runner digest in this historical receipt predates this
    # separate replay branch. Never relabel it with today's script hash.
    expected = inputs()
    expected["tests/alpha/pair.py"] = update["sources"]["tests/alpha/pair.py"]
    # Alpha 32 changes the physical service windows in the generator. The
    # current sources and all five builds are checked separately by media32.
    expected["scripts/dual_media.py"] = "2db46b9ced4e49183ce522e39cd65d166ccc41f8ee9f330533e354fd76d691de"
    require(c.digest(RECORD) == GUARD and c.digest(initial) == ORIGINAL == update["base"]
            and update["sources"] == expected
            and update["sdk"] == c.identity(c.lineage.campaign())
            and update["result"] == {"host_modes": 17, "ram_contrast": 1, "opt": [0, 2], "physical": "UNKNOWN"}
            and set(update["builds"]) == set(media.PAIRS), "review the generated examples")
    data = c.read(initial)
    for key, latest in update["builds"].items():
        old = data["builds"][key]
        a, b = old["row"], latest["row"]
        changed = {"control.c", "audit.c"} if key == "pair_build_only" else {"control.c"}
        require({**old, "row": b} == latest and a["config"] == b["config"]
                and a["source"]["toolchain"] == b["source"]["toolchain"]
                and a["image"]["ram"] == b["image"]["ram"] and a["elf"] != b["elf"]
                and a["project"].keys() == b["project"].keys()
                and {p for p, v in a["project"].items() if b["project"][p] != v} == changed,
                "write example change exceeds reviewed scope")
        data["builds"][key] = latest
    return data


HEADER = """#ifndef __SS_SERVICES_H
#define __SS_SERVICES_H
#include "ss_media.h"
#include "ss_store.h"
#define SS_STORAGE_WRITABLE 1u
#define SS_STORAGE_DEVICE 9u
#define SS_STORAGE_CONTROLLER_QUADSPI 1
#define SS_STORAGE_BUFFER_BYTES 1536u
#define SS_STORAGE_ROUTE_COUNT 2u
#define SS_STORAGE_CLIENT_COUNT 0u
#define SS_STORAGE_ROUTES_INIT {{{4u, SS_DIAGNOSTIC_FAULT}, 1u, 64u, 0u}, {{5u, SS_DIAGNOSTIC_LOG}, 0u, 64u, 5u}}
#define SS_STORAGE_TIMEOUT_TICKS 2000u
#endif
"""


def host():
    sdk = c.ROOT / "sdk/c"
    with tempfile.TemporaryDirectory(prefix="ss-pair-") as tmp:
        t = Path(tmp)
        source = t / "pair"
        media.make(source, "pair_build_only")
        audit = (source / "audit.c").read_text("utf8").split("void Audit_Run")[0]
        control = (source / "control.c").read_text("utf8")
        control = control[control.index("static void Control_Sample"):control.index("void Control_Run")]
        original = (c.ROOT / "examples/dual_storage/control.c").read_text("utf8")
        original = original[original.index("static void Control_Sample"):original.index("void Control_Run")]
        ports = (c.HERE / "storage.c").read_text("utf8").split("static SsStorageResult Medium_Advance(")[0]
        (t / "test_ports.inc").write_text(ports, "ascii")
        (t / "generated.inc").write_text(audit + control + original.replace("Control_Sample", "Control_RamSample"), "ascii")
        (t / "ss_services.h").write_text(HEADER, "ascii")
        for opt in ("0", "2"):
            binary = t / ("guards" + opt + ".exe")
            src = [sdk / "src" / ("ss_" + k + ".c") for k in ("storage", "store", "media", "diagnostics")]
            subprocess.run(["gcc", "-std=c11", "-O" + opt, "-Wall", "-Wextra", "-Werror", "-Wpedantic",
                            "-Wconversion", "-I", t, "-I", sdk / "include", c.HERE / "pair_guard.c",
                            *src, "-o", binary], check=True, timeout=45)
            for mode in range(18):
                result = subprocess.run([binary, str(mode)], capture_output=True, timeout=10)
                require(result.returncode == 0, (mode, result.stderr[-500:]))
            print("PASS previous RAM resubmission contrast and 17 generated card and NOR guards O" + opt)


if __name__ == "__main__":
    active()
    host()
