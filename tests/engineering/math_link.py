"""Link actual hard-float Arm GNU math calls and inspect the freestanding result."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PROGRAM = """#include "ss_kernel.h"
#include <math.h>
#include <errno.h>
static volatile float f = 0.5f;
void Blink_Run(void)
{
    for (;;) {
        float x = f;
        errno = 0;
        f = sinf(x) + cosf(x) + atan2f(x,x) + sqrtf(x) + (float)lroundf(x);
        if (errno || ss_kernel_time_sleep(1) != SS_OK) return;
    }
}
"""


def main():
    with tempfile.TemporaryDirectory(prefix="ss-math-") as tmp:
        path = Path(tmp)
        minimal = ROOT / "examples/minimal"
        (path / "blink.c").write_text(PROGRAM, "utf8")
        cfg = (minimal / "system.toml").read_text("utf8").replace("lto = true", "lto = false")
        (path / "system.toml").write_text(
            cfg.replace("[build]", "[build]\nlibm = true").replace("768", "2048"), "utf8")
        (path / "hardware.toml").write_bytes((minimal / "hardware.toml").read_bytes())
        for step in ("build", "verify"):
            p = subprocess.run([os.environ.get("SSRTOS_CLI", "ss"), step, path, "--json"],
                               env=dict(os.environ, SSRTOS_SDK=str(ROOT)), capture_output=True,
                               check=False, timeout=180)
            assert p.returncode == 0 and json.loads(p.stdout)["ok"], (p.stdout[-1800:], p.stderr)
        out = path / ".ss/build"
        names = subprocess.check_output(["arm-none-eabi-nm", "-g", "--defined-only",
                                         out / "firmware.elf"]).decode("ascii")
        found = set(line.split()[-1] for line in names.splitlines() if line.strip())
        expected = {"__errno", "sinf", "cosf", "atan2f", "sqrtf", "lroundf"}
        assert expected <= found, expected - found
        assert not {"_sbrk", "malloc", "_exit", "free"}.intersection(found)
        link = (out / "firmware.map").read_text("utf8")
        assert "libm.a" in link and "libc.a(" not in link
        print("PASS Arm GNU libm, errno storage and freestanding image")


if __name__ == "__main__":
    main()
