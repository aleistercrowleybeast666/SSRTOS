"""Generate pin-bound projects. Default profiles are strictly read-only. No probe access."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import alpha_support as c
import dual

sys.path[:0] = [str(c.ROOT / "scripts"), str(c.ROOT / "tests/host")]
from dual_media import CARD, CARD_APP, CARD_PINS, native, write, card_timing, generate
from dual_media import card_worker, check_timing, device_schedule
from editor import run
from image_check import alter

CASES = ("h743_nor", "f407_tf", "h743_tf")
PAIRS = ("pair_build_only", "f407_write_build_only")


def make(dest, case):
    if case in PAIRS:
        generate(dest, 2048, 6)
        if case == PAIRS[1]:
            # Build and verify CMD24 without a card. No hardware collector accepts this project.
            h = (c.ROOT / "examples/sd_read/hardware.toml").read_text("utf8")
            h = h.replace("read_blocks = 1", "read_blocks = 1, write_blocks = 1")
            write(dest / "hardware.toml", h.replace("524288", "131072"))
            t = device_schedule((dual.TEMPLATE / "system.toml").read_text("utf8"), two_devices=False)
            check_timing(t, two_devices=False)
            write(dest / "card.c", card_worker(2048, two_devices=False))
            write(dest / "README.md", "Build control only. This SDIO image writes LBA 2048. Do not flash.\n")
            write(dest / "system.toml", native(t, "samples", "card", "SDIO", 2048, 2048, True))
            shutil.copyfile(dual.TEMPLATE / "audit.c", dest / "audit.c")
        return
    if case not in CASES:
        raise ValueError(case)
    nor = case == "h743_nor"
    board = "f407ve" if case == "f407_tf" else "h743zi"
    dual.make(dest, board)
    controller = "archive" if nor else "SDIO" if case == "f407_tf" else "SDMMC1"
    first = 7 if nor else 0
    if nor:
        hw = (c.ROOT / "examples/storage_demo/hardware.toml").read_text("utf8")
        hw = hw.replace("init = 1 }", "init = 1, nor_blocks = 1 }")
    elif case == "f407_tf":
        hw = (c.ROOT / "examples/sd_read/hardware.toml").read_text("utf8").replace("524288", "131072")
    else:
        hw = (dest / "hardware.toml").read_text("utf8")
        hw += "\n[pins]\n" + CARD_PINS + CARD.replace(", write_blocks = 1", "")
    write(dest / "hardware.toml", hw)
    t = (dest / "system.toml").read_text("utf8").replace("write = true", "write = false")
    t = native(t, "samples", "card", controller, first, first, False)
    if not nor:
        t = card_timing(t)
    write(dest / "system.toml", t)
    card = CARD_APP.replace("CARD_SECTOR", str(first))
    if nor:
        card = card.replace("n < 512u", "n < 64u").replace("start < 28u", "start < 6u")
    # This is a real start/cancel before the peripheral issues a command.
    # A fresh poll with the same address must not start another request.
    address = "0x7000u" if nor else "0u"
    card = card.replace("    for (;;)", f"""    uint8_t buffer[512];
    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, {address}, NULL) != SS_WOULD_BLOCK ||
        ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_CANCEL, {address}, NULL) != SS_OK ||
        ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, {address}, buffer) != SS_STALE)
    {{
        return;
    }}
    for (;;)""")
    write(dest / "card.c", card)
    control = (dest / "control.c").read_text("utf8")
    control = control.replace('#include "ss_test.h"', '#include "ss_test.h"\n#include "ss_media.h"')
    control = control.replace("    uint32_t success = 0u, errors = 0u;", f"""    uint32_t success = 0u, errors = 0u;
    if (ss_driver_media_try(0u, SS_MEDIA_READ, {address}, NULL) != SS_DENIED) {{ return; }}""")
    start = control.index("            if ((*success")
    end = control.index("        }\n        else if", start)
    check = """            for (uint32_t i = 0u; i < reply.length; ++i)
            {
                if (reply.data[i] != 0xffu) { ++*errors; return; }
            }
""" if nor else ""
    control = control[:start] + check + "            ++*success;\n" + control[end:]
    control = control.replace("(*success & 1u) == 0u ? SS_STORAGE_WRITE : SS_STORAGE_READ", "SS_STORAGE_READ")
    control = control.replace(".offset = 0u, .length = 1u",
                              ".offset = (*success % " + ("128u" if nor else "16u") + ") * 32u, .length = 32u")
    write(dest / "control.c", control)
    _, sysfile = c.config(dest)
    owner = sysfile["apps"][1]
    c.require(owner["permissions"] == [dict(device=controller, rights=["read"], first=first,
                                          last=first, exclusive=True)], "media grant drift")
    c.require("write_blocks" not in hw and "SS_MEDIA_PROGRAM" not in card and
              "SS_MEDIA_ERASE" not in card, "must remain read-only")


def discriminate(project):
    """Keep genuine firmware intact. Mutate only files inside a temporary copy."""
    with tempfile.TemporaryDirectory(prefix="ss-media-table-") as scratch:
        dst = Path(scratch) / "check"
        shutil.copytree(project, dst)
        out = dst / ".ss/build"
        cli = shutil.which(os.environ.get("SSRTOS_CLI", "ss"))
        c.require(cli is not None, "add ss to PATH or set SSRTOS_CLI")
        verifier = Path(cli).with_name("ss-verify.exe" if os.name == "nt" else "ss-verify")
        original = (out / "firmware.elf").read_bytes()
        subprocess.run([verifier, dst], capture_output=True, check=True, timeout=60)
        for table, delta, reason in [
            ("ss_driver_media_try", 2, b"unexpected Thumb SVC instruction"),
            ("ss_table_DEVICES", 4, b"device table mismatch"),
            ("ss_table_GRANTS", 8, b"device authority mismatch"),
            ("ss_table_GRANTS", 12, b"device authority mismatch"),
            ("ss_table_GRANTS", 16, b"device authority mismatch"),
            ("ss_table_PINS", 3, b"pad table mismatch"),
        ]:
            alter(out, original, table, delta)
            fail = subprocess.run([verifier, dst], capture_output=True, timeout=60)
            c.require(fail.returncode == 4 and reason in fail.stdout + fail.stderr, table)
        print("PASS six independent linked controls", project.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES + PAIRS)
    parser.add_argument("project", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    if args.controls:
        discriminate(args.project)
    else:
        make(args.project, args.case)
        run("validate", args.project)
        print("Created", args.case, "without connecting to a probe")
