"""Dry-run first bench interface. No automatic board discovery or mass erase."""
import argparse
import hashlib
import os
import tempfile
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import tomllib

import samples

TARGETS = {"STM32F407VGT6": "stm32f4x", "STM32F103C8T6": "stm32f1x",
           "STM32G474RET6": "stm32g4x", "STM32H743ZIT6": "stm32h7x"}
ROOT = Path(__file__).resolve().parents[2]

def read_toml(path):
    with path.open("rb") as f:
        return tomllib.load(f)

def serial_session(args):
    import serial
    deadline = time.monotonic() + args.seconds
    pending = bytearray()
    with serial.Serial(port=None, baudrate=args.baud, timeout=0.25, write_timeout=1) as stream:
        stream.dtr = False
        stream.rts = False
        stream.port = args.port
        stream.open()
        if args.send:
            stream.write(args.send.encode('ascii') + b'\r\n')
        while time.monotonic() < deadline:
            data = stream.read(max(1, min(4096, stream.in_waiting)))
            if data:
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
                if args.expect:
                    pending.extend(data)
                    if args.expect.encode() in pending:
                        return
                    del pending[:-4096]
    if args.expect:
        raise SystemExit("SS715 expected UART output missing")

def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=["flash", "debug", "monitor", "cycles"])
    parser.add_argument("project", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--protected-dev", action="store_true")
    parser.add_argument("--send", help="one ASCII Shell command after serial open")
    parser.add_argument("--confirm", help="exact MCU@board under test")
    parser.add_argument("--probe", help="confirmed ST-Link serial number")
    parser.add_argument("--port", help="confirmed serial device")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--expect")
    args = parser.parse_args()
    path = args.project.resolve(strict=True)
    if path.is_relative_to(ROOT / "tests/simulation"):
        raise SystemExit("SS710 simulation fixtures cannot be used on hardware")
    hw = read_toml(path / "hardware.toml")
    system = read_toml(path / "system.toml")
    if args.execute and system["mode"] == "Protected" and not args.protected_dev:
        raise SystemExit("SS722 Protected development operation needs --protected-dev")
    model = hw["mcu"]
    target = TARGETS.get(model)
    if not target:
        raise SystemExit("SS711 unsupported probe configuration")
    expected = model + "@" + hw["board"]
    if args.execute and args.confirm != expected:
        raise SystemExit("SS712 confirm the exact test MCU and board")
    if args.action == "monitor":
        if not (0 < args.seconds <= 3600 and 300 <= args.baud <= 4000000):
            raise SystemExit("SS723 out of range duration or baud")
        if args.send and not re.fullmatch(r"[ -~]{1,96}", args.send):
            raise SystemExit("SS724 expected one printable ASCII command")
        if args.execute and not args.port:
            raise SystemExit("SS713 specify the serial port")
        if not args.execute:
            print(json.dumps(dict(dry_run=True, board=expected, port=args.port, baud=args.baud,
                                  seconds=args.seconds, send=args.send, expect=args.expect)))
            return
        serial_session(args)
        return
    if args.execute and not re.fullmatch(r"[A-Za-z0-9_-]{3,64}", args.probe or ""):
        raise SystemExit("SS714 specify the exact probe serial")
    out = path / ".ss" / ("protected-dev" if system["mode"] == "Protected" else "build")
    cmd = ["openocd", "-c", "bindto 127.0.0.1", "-c", "tcl port disabled",
           "-c", "telnet port disabled", "-f", "interface/stlink.cfg",
           "-c", "adapter serial " + (args.probe or "<serial>"), "-f", "target/" + target + ".cfg",
           "-c", "adapter speed 1000"]
    if args.action == "cycles":
        if model != "STM32F407VGT6" or system["mode"] != "Standard" or not system["kernel"].get("cycle_trace"):
            raise SystemExit("SS725 cycle tracing must be explicitly selected on Standard F407")
        cmd += ["-c", "gdb port disabled", "-f", "capture.cfg"]
    elif args.action == "flash":
        cmd += ["-c", "program firmware.elf verify reset exit"]
    else:
        cmd += ["-c", "init", "-c", "reset halt"]
    if not args.execute and args.action != "cycles":
        print(json.dumps(dict(dry_run=True, board=expected, cwd=str(out), command=cmd,
                              debug_client=["arm-none-eabi-gdb", "firmware.elf",
                                            "-ex", "target extended-remote localhost:3333"])))
        return
    if out.resolve(strict=True) != out or not (out / "firmware.elf").is_file():
        raise SystemExit("SS716 missing or redirected build output")
    resolved = json.loads((out / "resolved.json").read_text(encoding="utf-8"))
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    if report["simulation"] or resolved["hardware"]["mcu"] != model or resolved["hardware"]["board"] != hw["board"]:
        raise SystemExit("SS717 unexpected or simulated firmware")
    exe = "ss.exe" if os.name == "nt" else "ss"
    choices = [ROOT / "dist" / exe, ROOT / "target/debug" / exe]
    cli = os.environ.get("SSRTOS_CLI") or next((str(p) for p in choices if p.is_file()), None)
    if not cli:
        raise SystemExit("SS718 build or install the SSRTOS verifier first")
    verify = [cli, "verify", str(path), "--json"]
    if system["mode"] == "Protected":
        verify.append("--protected-dev")
    checked = subprocess.run(verify, capture_output=True, env=dict(os.environ, SSRTOS_SDK=str(ROOT)))
    if checked.returncode:
        raise SystemExit("SS719 build is stale, modified or unverified")
    evidence = json.loads(checked.stdout)["data"]
    raw = (out / "firmware.elf").read_bytes()
    if evidence["simulation"] or hashlib.sha256(raw).hexdigest() != evidence["elf_sha256"]:
        raise SystemExit("SS720 firmware changed after verification")
    # Keep a private copy for OpenOCD so that a concurrent rebuild cannot
    # substitute a different image while a programming session is running.
    with tempfile.TemporaryDirectory(prefix="ss-bench-") as tmp:
        folder = Path(tmp)
        local = folder / "firmware.elf"
        local.write_bytes(raw)
        if args.action == "cycles":
            address, segments = samples.range_plan(local)
            plan = samples.commands(address, segments)
            if not args.execute:
                print(json.dumps(dict(dry_run=True, board=expected, command=cmd, capture=plan,
                                      elf=evidence["elf_sha256"], halts_temporarily=True)))
                return
            (folder / "capture.cfg").write_text("\n".join(plan) + "\n", encoding="ascii")
            subprocess.run(cmd, cwd=tmp, check=True, stdout=sys.stderr)
            capture = samples.compare(folder, segments, hw["cpu_hz"])
            capture.update(board=expected, elf=evidence["elf_sha256"], probe=args.probe,
                           observed_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            print(json.dumps(capture))
        else:
            subprocess.run(cmd, cwd=tmp, check=True)

if __name__ == "__main__":
    main()
