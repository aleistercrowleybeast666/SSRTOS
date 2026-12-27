"""Build a resident-loader application without a probe, installer or MCU."""
import json
import os
from pathlib import Path
import shutil
from struct import unpack_from
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/host"))
from flash_layout import check_flash

BOARD = """version = 1
mcu = "STM32G474RET6"
package = "LQFP64"
board = "loader"
cpu_hz = 16000000
flash_offset_bytes = 32768
flash_bytes = 229376
ram_bytes = 98304
"""


def main():
    with tempfile.TemporaryDirectory(prefix="ss-slot-") as tmp:
        path = Path(tmp)
        config = path / "hardware.toml"
        config.write_text(BOARD, "utf8")
        for name in ("system.toml", "blink.c"):
            shutil.copyfile(ROOT / "examples/minimal" / name, path / name)

        def call(action, error=None):
            cmd = [os.environ.get("SSRTOS_CLI") or "ss", action, str(path), "--json"]
            res = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=180,
                                 env=dict(os.environ, SSRTOS_SDK=str(ROOT)))
            raw = json.loads(res.stdout)
            if error:
                assert res.returncode and raw["code"] == error, raw.get("message")
            else:
                assert not res.returncode and raw["ok"], raw.get("message")
            return raw.get("data")

        assert call("editor")["model"]["hardware"]["flash_offset_bytes"] == 32768
        call("build")
        call("verify")
        out = path / ".ss/build"
        flash = json.loads((out / "image.json").read_bytes())["flash"]
        assert (flash["base"], flash["capacity"]) == (0x08008000, 229376)
        check_flash(out, flash)
        payload = (out / "firmware.bin").read_bytes()
        msp, entry = unpack_from("<II", payload)
        assert msp == 0x20018000 and entry & 1
        assert 0x08008100 <= entry < min(0x08040000, 0x08008000 + len(payload))
        # Even the lower-level programmer independently requires a reset image.
        sys.path.insert(0, str(ROOT / "tests/hardware"))
        import swd
        try:
            swd.flash_ranges((out / "firmware.elf").read_bytes(), "STM32G474RET6", 229376)
        except ValueError as exc:
            assert "missing reset image" in str(exc)
        else:
            raise AssertionError("low-level programmer accepted a displaced vector")
        call("test", "SS512")
        call("flash", "SS722")  # dry plan, never pass --execute
        config.write_text(BOARD.replace("32768", "32769"), "utf8")
        call("validate", "SS203")
        print("PASS application slot, ELF/HEX/BIN, editor, rejected misalignment, simulation and flash plan")


if __name__ == "__main__":
    main()
