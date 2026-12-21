"""No probe is accessed here. Use GCC to test the demo state machines."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/hardware"))
import nor_fixture as nor


def run():
    with tempfile.TemporaryDirectory(prefix="ss-demo-") as root:
        tmp = Path(root)

        def execute(case, source, include, *args):
            binary = tmp / (case + ".exe")
            subprocess.run(["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Wconversion",
                            "-Werror", "-Isdk/c/include", "-I" + str(include),
                            "tests/host/" + source, *args, "-o", binary], cwd=ROOT, check=True)
            subprocess.run([binary], check=True)

        execute("display", "display.c", "examples/display_demo", "examples/display_demo/ssd1306.c")
        for case in ("nor_program", "nor_cleanup"):
            d = nor.create(tmp / case, case)
            stage, digest = nor.STAGES[case], "8" * 64
            execute(case, "nor_action.c", d, "-DNOR_STAGE=" + str(stage), d / "action.c")
            token = f"W25Q64JV@0x007000+4096:{case}:{digest}"
            with patch.dict(os.environ, SSRTOS_NOR_SCRATCH=token):
                nor.confirm(case, digest, True)
                for name, elf, dap in ((case, "9"*64, True), (case, digest, False),
                                       ("nor_cleanup" if stage == 1 else "nor_program", digest, True)):
                    try:
                        nor.confirm(name, elf, dap)
                    except SystemExit:
                        continue
                    raise AssertionError("wrong approval accepted")
            (d / "action.c").write_bytes(b"")
            try:
                nor.check(d, case)
            except ValueError:
                continue
            raise AssertionError("changed test accepted")
    print("PASS opt-in for a single operation, sector and image")


if __name__ == "__main__":
    run()
