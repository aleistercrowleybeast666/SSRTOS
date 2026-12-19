"""Compile independently selected services with no other optional facilities."""
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CASES = [
    ("work_queue=1", "ss_service_work_submit"),
    ("log=true", "ss_service_log_write"),
    ("watchdog_ticks=20\nwatchdog_apps=['blink']", "ss_service_watchdog_feed"),
    ("parameters=[{owner='blink',name='p',minimum=0,maximum=2,initial=1}]", "ss_service_parameter_get"),
    ("shell='blink'", "ss_service_shell_query"),
]

def main():
    env = dict(os.environ, SSRTOS_SDK=str(ROOT))
    cli = ROOT / "target/debug/ss"
    base = ROOT / "examples/minimal"
    with tempfile.TemporaryDirectory(prefix="ss-services-") as tmp:
        path = Path(tmp)
        for name in ("hardware.toml", "blink.c"):
            (path / name).write_bytes((base / name).read_bytes())
        sys = (base / "system.toml").read_text(encoding="utf-8").replace("768", "2048")
        for config, required in CASES:
            (path / "system.toml").write_text(sys + "\n[services]\n" + config + "\n", encoding="utf-8")
            subprocess.run([cli, "build", path], check=True, env=env, stdout=subprocess.DEVNULL)
            binary = path / ".ss/build/firmware.elf"
            nm = subprocess.check_output(["arm-none-eabi-nm", binary], text=True)
            for _, symbol in CASES:
                if (symbol in nm) != (required == symbol):
                    raise RuntimeError(f"{symbol} inconsistent with {config}")
            print("PASS", required)

if __name__ == "__main__":
    main()
