"""Interact with the regular MPU firmware through the QEMU USART2 backend."""
import argparse
from pathlib import Path
import queue
import subprocess
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
FIRMWARE = ROOT / "examples/shell/.ss/build/firmware.elf"
CHECKS = [
    ("help", "sensor scale <u32>"),
    ("sys info", "SSRTOS 0.1 shell_console"),
    ("sys uptime", "ticks="),
    ("app list", "sensor Running"),
    ("thread list", "Console_Run Running"),
    ("thread stack", "sampled_peak="),
    ("thread budget", "app_exhausted="),
    ("device list", "USART2 enabled"),
    ("comm list", "sensor.changed Event"),
    ("bus list", "@sample <- sensor.sample"),
    ("bus status", "sent="),
    ("fault list", "none"),
    ("log level 3", "ok"),
    ("log show sensor", "code=1"),
    ("log status sensor", "capacity=8"),
    ("log status unknown", "command failed"),
    ("work status sensor", "periodic=1 events=1"),
    ("work status console", "capacity=4 used=0"),
    ("trace status", "enabled=0"),
    ("trace start", "ok"),
    ("trace status", "enabled=1"),
    ("sensor status", "value=2"),
    ("sensor scale 8", "value=8"),
    ("sensor status", "value=8"),
    ("sensor scale 11", "command failed"),
    ("sensor scale 4294967296", "command failed"),
    ("trace stop", "ok"),
    ("trace show", "source="),
    ("fs ls", "board.txt"),
    ("fs cat welcome.txt", "SSRTOS console on UART2"),
    ("fs cat ../bad", "command failed"),
    ("watchdog status", "expired_mask=0"),
    ("watchdog status sensor", "monitored=1 period=500"),
    ("watchdog status console", "monitored=0"),
    ("app pause sensor", "accepted"),
    ("app list", "sensor Paused"),
    ("sensor status", "wrong state"),
    ("app resume sensor", "accepted"),
    ("sensor status", "value=8"),
    ("app stop sensor", "accepted"),
    ("app list", "sensor Stopped"),
    ("sensor status", "wrong state"),
    ("app start sensor", "accepted"),
    ("sensor status", "value=2"),
    ("app restart sensor", "accepted"),
    ("app list", "sensor Running generation=3"),
    ("app stop console", "denied"),
    ("read 0x40000000", "unknown command"),
    ("sys info extra extra", "command failed"),
    ("x" * 120, "overflow"),
    ("sys info", "SSRTOS 0.1"),
]

def run(firmware=FIRMWARE, checks=CHECKS, name="shell"):
    cmd = ["qemu-system-arm", "-M", "netduinoplus2", "-nographic", "-monitor", "none",
           "-serial", "null", "-serial", "stdio", "-no-reboot", "-kernel", str(firmware)]
    process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, bufsize=0)
    incoming = queue.Queue()
    transcript = []

    def pump():
        while data := process.stdout.read(256):
            incoming.put(data)
        incoming.put(None)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()

    def expect(command, pattern):
        buf = bytearray()
        deadline = time.monotonic() + 4
        while not buf.endswith(b"ss> "):
            try:
                item = incoming.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                item = None
            if item is None or len(buf) > 4096:
                raise AssertionError((command, bytes(buf), process.poll()))
            buf.extend(item)
        value = buf.decode("utf-8", errors="replace").replace("\r", "")
        transcript.append(command + "\n" + value)
        matches = pattern in value if isinstance(pattern, str) else pattern.search(value)
        if not matches:
            raise AssertionError((command, pattern, value))
    try:
        expect("", "SSRTOS console 0.1")
        for command, expected in checks:
            for byte in (command + "\n").encode():
                process.stdin.write(bytes([byte]))
                # The simulated UART has one receive register. Pace host writes
                # across scheduler sleeps even when the guest is descheduled.
                time.sleep(0.025)
            expect(command, expected)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        reader.join(timeout=1)
        firmware.with_name("uart.log").write_text("".join(transcript), encoding="utf-8")
    print(f"PASS SSRTOS UART2 {name} {len(checks)} requests")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust", action="store_true")
    if parser.parse_args().rust:
        checks = [(command, expected.replace("shell_console", "rust_console"))
                  for command, expected in CHECKS]
        checks.extend([("sys infx\bo", "SSRTOS 0.1"), ("sys i\x00nfo", "overflow"),
                       ("sys info", "SSRTOS 0.1")])
        run(ROOT / "examples/rust_console/.ss/build/firmware.elf", checks, "rust_console")
    else:
        run()
