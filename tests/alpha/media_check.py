"""Offline checks. Table mutations only affect temporary copies."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path
import media
import alpha_support as c
from editor import run


def adapter(tmp):
    sdk = c.ROOT / "sdk/c"
    for bus in ("SDIO", "SDMMC1", "QUADSPI"):
        for write in (0, 1):
            (tmp / "ss_services.h").write_text(
                '#include "ss_media.h"\n#include "ss_store.h"\n#define SS_STORAGE_DEVICE 9u\n'
                f"#define SS_STORAGE_CONTROLLER_{bus} 1\n#define SS_STORAGE_WRITABLE {write}u\n"
                + ("#define SS_STORAGE_CARD_MAX_BLOCKS 4u\n" if bus == "SDMMC1" else ""), "ascii")
            binary = tmp / f"{bus}{write}.exe"
            for opt in ("-O0", "-O2"):
                subprocess.run(["gcc", "-std=c11", opt, "-Werror", "-Wall", "-Wextra", "-Wpedantic",
                                "-Wconversion", "-I", tmp, "-I", sdk / "include", c.HERE / "media_adapter.c",
                                sdk / "src/ss_media.c", "-o", binary], check=True)
                subprocess.run([binary], check=True, timeout=5)


def invalid(folder):
    count = 0
    for case in media.CASES:
        project = folder / case
        media.make(project, case)
        h, s = [project / (n + ".toml") for n in ("hardware", "system")]
        hw, sys = h.read_text("utf8"), s.read_text("utf8")
        key = "nor_blocks" if case == "h743_nor" else "read_blocks"
        run("validate", project)
        for file, old, new, code in [
            (h, key + " = 1", key + " = 0", "SS208"),
            (h, key + " = 1", key + " = 2", "SS208"),
            (h, key + " = 1", key + " = 1, write_blocks = 2", "SS208"),
            (h, key + " = 1", key + " = 1, write_blocks = 1", "SS328"),
            (s, 'rights = ["read"]', 'rights = ["read","write"]', "SS316"),
            (s, 'rights = ["read"]', 'rights = ["read","dma"]', "SS316"),
            (s, 'rights = ["read"]', 'rights = ["reset"]', "SS316"),
            (s, "exclusive = true", "exclusive = false", "SS316"),
            (s, 'owner = "card"', 'owner = "control"', "SS328"),
            (s, 'backend = "Device"\ndevice = "' + ("archive" if case == "h743_nor" else
             "SDIO" if case == "f407_tf" else "SDMMC1") + '"', 'backend = "Ram"', "SS208"),
        ]:
            src = hw if file == h else sys
            c.require(old in src, "bad fixture")
            file.write_text(src.replace(old, new, 1), "utf8")
            run("validate", project, error=code)
            file.write_text(src, "utf8")
            count += 1
        if case == "h743_nor":
            s.write_text(sys.replace("last = 7", "last = 2048"), "utf8")
            run("validate", project, error="SS316")
            count += 1
    print("PASS", count, "media plan rejection checks")


def linked(project, case):
    expected, hw, system = c.describe(media.make, case)
    c.require(c.files(project) == expected and c.config(project) == (hw, system), "project drift")
    row, extra, tools, sdk = c.board_delta.inspect(project.resolve())
    c.require(row["mode"] == "Protected" and row["project"] == {k: v for k, v in expected.items() if k != "README.md"}
              and sdk == c.lineage.current() and tools == c.read(c.board_delta.BUILDS)["tools"][row["source"]["toolchain"]],
              "unrecognized protected build")
    out = project / ".ss/build"
    text = subprocess.check_output(["arm-none-eabi-nm", "-C", out / "firmware.elf"]).decode("utf8")
    c.require(" ss_driver_media_try" in text and " ss_driver_sd_read_try" not in text
              and " ss_driver_qspi_identify" not in text, "wrong ABI")
    c.require(bool(re.search(r"::sd::(?:Reader|Stream<[^>]*>)::transmit",text)) == (case in media.PAIRS)
              and ("::next_write" in text) == (case == "pair_build_only"), "unexpected write paths")
    return dict(case=case, sdk=c.identity(sdk), row=row, proofs=extra["theorems"],
                sectors=[a.get("permissions", []) for a in system["apps"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--integration", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-media-") as scratch:
        folder = Path(scratch)
        adapter(folder)
        invalid(folder)
        if args.integration:
            for key in media.CASES + media.PAIRS:
                dest = folder / ("build_" + key)
                media.make(dest, key)
                run("build", dest)
                run("verify", dest)
                media.discriminate(dest)
                print(key, linked(dest, key)["row"]["elf"])
