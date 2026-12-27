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

# ss invokes Python in isolated mode. Add only this SDK's helper directory,
# never the project under test or the caller's current working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import control_loop
import demos
import guard
import inspection
import job_trace
import latency
import service_probe
import service_load
import samples
import schedule_trace
import swd

TARGETS = {name: device.target for name, device in swd.DEVICES.items()}
ROOT = Path(__file__).resolve().parents[2]

def validate_guard_plan(hw, system):
    """Recognize the two reviewed F407 stepped layouts, leaving the historical plan immutable."""
    if hw.get("mcu") == "STM32F407VET6" and system.get("name") == "bench_stepped":
        original = tomllib.loads(guard.stepped.system_source("f407ve"))
        guard.validate_plan(hw, original)
        if [(app["name"], app["flash_bytes"]) for app in original["apps"]] != [
                ("worker", 8192), ("supervisor", 8192)]:
            raise ValueError("changed stepped reference")
        for app in original["apps"]:
            app["flash_bytes"] = 4096
        if json.dumps(system, sort_keys=True) == json.dumps(original, sort_keys=True):
            return
    guard.validate_plan(hw, system)


def validate_guard_image(image, system, model):
    guard.validate_layout(image, system["name"], model)
    if system["name"] == "bench_stepped":
        requested = [(app["name"], app["flash_bytes"]) for app in system["apps"]]
        linked = [(app["name"], app["partition"]["flash_bytes"]) for app in image["applications"]]
        if requested != linked or any(not 0 < app["flash_image_bytes"] <= app["partition"]["flash_bytes"]
                                      for app in image["applications"]):
            raise ValueError("stepped application slots differ from verified image")


def check_planned_elf(digest):
    """Optional per-subprocess pin for a prepared bench attempt, never a path."""
    expected = os.environ.get("SSRTOS_BENCH_ELF")
    if expected is not None and (not re.fullmatch("[0-9a-f]{64}", expected) or expected != digest):
        raise SystemExit("SS720 firmware no longer matches the bench plan")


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

def uart_witness(port, probe):
    """Count only exact test sentences on this probe's virtual serial port."""
    import serial
    from serial.tools.list_ports import comports
    found = [p for p in comports() if p.device == port and p.serial_number == probe]
    if len(found) != 1:
        raise SystemExit("SS731 serial port does not belong to the selected probe")
    payload = b"SSRTOS UART1 HSI\r\n"
    data = bytearray()
    with serial.Serial(port=None, baudrate=115200, timeout=0.2) as dev:
        dev.dtr = False
        dev.rts = False
        dev.port = port
        dev.open()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            data.extend(dev.read(64))
    count = data.count(payload)
    return dict(expected_frames_received=count, rx_octets=len(data), seconds=2.0,
                serial_verified=count >= 2, host_tx=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=["identify", "flash", "debug", "monitor", "cycles", "observe", "inspect"])
    parser.add_argument("project", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--halt-check", action="store_true", help="pause CPU to verify sleeping Flash before live sampling")
    parser.add_argument("--send", help="one ASCII Shell command after serial open")
    parser.add_argument("--confirm", help="exact MCU@board under test")
    parser.add_argument("--adapter", choices=["stlink", "cmsis-dap"], default="stlink")
    parser.add_argument("--probe", help="confirmed probe serial number")
    parser.add_argument("--port", help="confirmed serial device")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--expect")
    args = parser.parse_args()
    if args.halt_check and args.action != "observe":
        raise SystemExit("SS729 --halt-check applies to observe only")
    path = args.project.resolve(strict=True)
    if path.is_relative_to(ROOT / "tests/simulation"):
        raise SystemExit("SS710 simulation fixtures cannot be used on hardware")
    hw = read_toml(path / "hardware.toml")
    if args.action == "flash" and "flash_offset_bytes" in hw:
        raise SystemExit("SS722 application slot uses a resident loader. Use the board-specific updater with the checked application image")
    system = read_toml(path / "system.toml")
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
    guard_case = system["name"] in guard.CASES
    if guard_case:
        try:
            validate_guard_plan(hw, system)
        except (ValueError, KeyError, TypeError) as error:
            raise SystemExit(f"SS730 {error}") from None
    dap = args.adapter == "cmsis-dap"
    if guard_case and not dap:
        raise SystemExit("SS730 select CMSIS-DAP for dedicated guard tests")
    serial = args.probe or "SERIAL"
    if dap and model not in swd.DEVICES:
        raise SystemExit("SS726 CMSIS-DAP identity profile unavailable")
    if args.action in ("observe", "identify", "inspect") and not dap:
        raise SystemExit("SS726 select --adapter cmsis-dap for live memory observations")
    if args.action == "identify":
        plan = {"dry_run": not args.execute, "board": expected, "probe": serial, "writes": False}
        if args.execute:
            plan.update(swd.identify(serial, model))
        print(json.dumps(plan))
        return
    out = path / ".ss" / "build"
    cmd = ["openocd", "-c", "bindto 127.0.0.1", "-c", "tcl port disabled",
           "-c", "telnet port disabled", "-f", "interface/stlink.cfg",
           "-c", "adapter serial " + (args.probe or "<serial>"), "-f", "target/" + target + ".cfg",
           "-c", "adapter speed 1000"]
    if dap:
        cmd = swd.interface(serial) + ["-f", "target/" + target + ".cfg", "-c", "adapter speed 1000"]
    schedule = system["kernel"].get("schedule_trace", False)
    jobs = system["kernel"].get("job_trace", False)
    timing = system["name"] in ("bench_latency", "bench_compact")
    if timing:
        latency.validate(hw, system)
    if system["name"] in demos.CASES and args.action in ("flash", "observe"):
        demos.validate(hw, system)
        if system["name"] in demos.nor_fixture.CASES:
            demos.nor_fixture.check(path, system["name"])
        if system["name"] in demos.MEDIA:
            demos.media_fixture.check(path, system["name"])
    if system["name"] in service_probe.PLANS:
        service_probe.validate(hw, system)
    if system["name"] == service_load.CASE:
        service_load.validate(hw, system)
    if system["name"] == control_loop.CASE:
        control_loop.validate(hw, system)
    if args.action == "cycles":
        if (model not in swd.DEVICES or system["mode"] != "Standard"
                or sum((schedule, jobs, timing, system["kernel"].get("cycle_trace", False))) != 1):
            raise SystemExit("SS725 select one Standard M4/M7 trace option")
        if (schedule or jobs or timing) and not dap:
            raise SystemExit("SS725 select CMSIS-DAP for schedule and job traces")
        cmd += ["-c", "gdb port disabled", "-f", "capture.cfg"]
    elif args.action == "inspect":
        if system["mode"] != "Standard" or not system.get("services", {}).get("debug_snapshot"):
            raise SystemExit("SS732 enable debug_snapshot in a Standard console")
    elif args.action == "flash":
        if dap:
            cmd = swd.program_command(serial, model, hw["flash_bytes"])
        else:
            cmd += ["-c", "gdb port disabled", "-c", swd.programming_script(model, hw["flash_bytes"])]
    elif args.action == "observe":
        if not args.execute:
            print(json.dumps(dict(dry_run=True, board=expected, probe=serial, writes=False,
                                  halts_temporarily=args.halt_check, action="read checked bench status")))
            return
    else:
        if dap:
            cmd += ["-c", "gdb port 3333"]
        cmd += ["-c", "init", "-c", "reset halt"]
    if not args.execute and args.action not in ("cycles", "inspect"):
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
    checked = subprocess.run(verify, capture_output=True, env=dict(os.environ, SSRTOS_SDK=str(ROOT)))
    if checked.returncode:
        raise SystemExit("SS719 build is stale, modified or unverified")
    evidence = json.loads(checked.stdout)["data"]
    decision = evidence.get("verification", {})
    if (evidence.get("mode") != system["mode"] or decision.get("scope") != "artifact"
            or decision.get("status") != "PASS" or decision != report.get("verification")
            or evidence.get("status") != report.get("status")):
        raise SystemExit("SS719 mode or artifact assessment did not match the checked report")
    image_file = (out / "image.json").read_bytes()
    if hashlib.sha256(image_file).hexdigest() != evidence["image_sha256"]:
        raise SystemExit("SS720 image report changed after verification")
    image = json.loads(image_file)
    if image.get("mode") != system["mode"]:
        raise SystemExit("SS720 decoded mode does not match the project")
    if guard_case:
        try:
            validate_guard_image(image, system, model)
        except (ValueError, KeyError, TypeError) as error:
            raise SystemExit(f"SS730 {error}") from None
    raw = (out / "firmware.elf").read_bytes()
    if evidence["simulation"] or hashlib.sha256(raw).hexdigest() != evidence["elf_sha256"]:
        raise SystemExit("SS720 firmware changed after verification")
    if args.execute and args.action in ("flash", "observe", "inspect", "cycles"):
        check_planned_elf(evidence["elf_sha256"])
        if args.action == "flash":
            demos.nor_fixture.confirm(system["name"], evidence["elf_sha256"], dap)
    # Keep a private copy for OpenOCD so that a concurrent rebuild cannot
    # substitute a different image while a programming session is running.
    with tempfile.TemporaryDirectory(prefix="ss-bench-") as tmp:
        folder = Path(tmp)
        local = folder / "firmware.elf"
        local.write_bytes(raw)
        if args.action == "inspect":
            try:
                address, length = inspection.plan(local, image, hw, system)
                result = dict(dry_run=not args.execute, board=expected, probe=serial, model=model,
                              elf=evidence["elf_sha256"], writes=False, halted_for_sampling=False,
                              format="SSD1", bytes=length, test=system["name"])
                if args.execute:
                    ranges = swd.flash_ranges(raw, model, hw["flash_bytes"])
                    result.update(swd.identify(serial, model))
                    result.update(inspection.fetch(serial, model, folder, address, length, ranges))
                    result["observed_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                raise SystemExit(f"SS732 {error}") from None
            print(json.dumps(result))
            return
        if args.execute and (dap or args.action == "flash"):
            ranges = swd.flash_ranges(raw, model, hw["flash_bytes"])
            preflight = {}
            if dap:
                preflight = (swd.confirm_core(serial, model) if args.action in ('flash', 'cycles') or args.halt_check else swd.identify(serial, model))
            if args.action == "flash":
                # Use the immutable, rechecked ELF extents. Reserving extra
                # Flash in the project does not imply it will be programmed.
                extent = max(base + len(data) for base, data in ranges) - 0x08000000
                cmd[-1] = swd.programming_script(model, extent)
                log = swd.invoke(cmd, cwd=tmp, timeout=120,
                                 retry_examine=dap and swd.DEVICES[model].device == 0x450)
                held = swd.summary(log)
                if log.count("SS_EXAMINE_ALIAS"):
                    held["examine_retries"] = log.count("SS_EXAMINE_ALIAS")
                if "SS_VERIFIED" not in log or any(held[k] != v for k, v in preflight.items()):
                    raise SystemExit("SS727 verify or identity mismatch")
                print(log, file=sys.stderr)
                print(json.dumps(dict(board=expected, probe=serial, model=model, **held,
                                      elf=evidence["elf_sha256"], verified=True, status=evidence["status"],
                                      lean_theorems=evidence["lean_theorems"], artifact=decision["status"],
                                      mode=system["mode"], config=image.get("configuration_sha256"),
                                      segments=[(hex(a), len(b)) for a, b in ranges],
                                      observed_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))))
                return
            if args.action == "observe":
                if guard_case:
                    result = guard.observe(serial, model, out, folder, image, ranges, system["name"],
                                           args.seconds, args.halt_check)
                elif system["name"] in demos.CASES:
                    result = demos.observe(serial, model, out, folder, image, ranges,
                                           system["name"], args.seconds, args.halt_check)
                elif system["name"] in service_probe.PLANS:
                    result = service_probe.observe(serial, model, out, folder, image, ranges,
                                                   system["name"], args.seconds, args.halt_check)
                else:
                    if system["name"] not in ("bench_boot", "bench_core", "bench_adc", "bench_timer", "bench_oled", "bench_qspi", "bench_fdcan", "bench_dma", "bench_uart", "bench_bxcan", "bench_realtime", "bench_frames", "bench_blocks", "bench_events") or (
                            hw.get("dcache") and system["name"] != "bench_dma"):
                        raise SystemExit("SS728 expected an uncached bench project")
                    result = swd.observe(serial, model, local, ranges, system["name"], args.seconds, args.halt_check, image, out)
                    if system["name"] == "bench_uart" and args.port:
                        result["serial_witness"] = uart_witness(args.port, serial)
                print(json.dumps(dict(board=expected, probe=serial, model=model, **preflight,
                                      elf=evidence["elf_sha256"], **result,
                                      observed_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))))
                return
        if args.action == "cycles":
            if dap:
                if timing:
                    area, size = latency.area(local, image), latency.LENGTH
                else:
                    area = image["schedule_trace" if schedule else "job_trace" if jobs else "cycle_trace"]
                    size = schedule_trace.LENGTH if schedule else job_trace.LENGTH if jobs else samples.LENGTH
                if not area or area["bytes"] != size:
                    raise ValueError("unexpected linked trace ABI")
                segments = swd.flash_ranges(raw, model, hw["flash_bytes"])
                finish = None
                if not (schedule or jobs) and system["name"] == "benchmark":
                    finish = swd.application_symbol(out, folder, image, "bench", "s_bench_finish", 4)
                stack = latency.stack_floor(model, image) if system["name"] == "bench_compact" else None
                witnesses = (service_load.addresses(out, folder, image)
                             if system["name"] == service_load.CASE else None)
                loop = (control_loop.addresses(out, folder, image)
                        if system["name"] == control_loop.CASE else None)
                plan = swd.cycle_plan(model, area["address"], size, segments, finish, stack, witnesses, loop)
            else:
                if not model.startswith("STM32F407"):
                    raise SystemExit("SS725 select CMSIS-DAP for this chip")
                address, segments = samples.range_plan(local)
                plan = samples.commands(address, segments)
            if not args.execute:
                print(json.dumps(dict(dry_run=True, board=expected, command=cmd, capture=plan,
                                      elf=evidence["elf_sha256"], halts_temporarily=True)))
                return
            (folder / "capture.cfg").write_text("\n".join(plan) + "\n", encoding="ascii")
            if dap:
                log = swd.invoke(cmd, cwd=tmp, timeout=90)
                print(log, file=sys.stderr)
                status = swd.cycle_status(log, model, hw["cpu_hz"] // system["kernel"]["tick_hz"] - 1,
                                          finish, preflight)
            else:
                subprocess.run(cmd, cwd=tmp, check=True, stdout=sys.stderr)
                status = {}
            if timing:
                capture = latency.compare(folder, segments, hw, image, path, system["name"])
            elif jobs:
                capture = job_trace.compare(folder, segments, hw, resolved["system"])
                if system["name"] == control_loop.CASE:
                    control_loop.observe(folder, capture, image, hw["cpu_hz"])
                if system["name"] == "bench_jobs":
                    app, = image["applications"]
                    if app["name"] != "control":
                        raise ValueError("unexpected job fixture application")
                    capture.update(application_sha256=app["bin_sha256"],
                                   flash_programmed=image["flash"]["programmed_bytes"],
                                   ram_reserved=image["ram"]["loaded_or_reserved"],
                                   trace_reserved=area["bytes"] + area["pending_bytes"])
            elif system["name"] == service_load.CASE:
                capture = service_load.compare(folder, segments, hw["cpu_hz"])
            elif schedule:
                capture = schedule_trace.compare(folder, segments, hw, resolved["system"])
            else:
                capture = samples.compare(folder, segments, hw["cpu_hz"])
            capture.update(model=model, matched_elf=True, **status)
            if dap and finish is not None:
                capture.update(result="PASS" if capture["all_slots_filled"] else "PARTIAL")
            capture.update(board=expected, elf=evidence["elf_sha256"], probe=args.probe,
                           observed_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            print(json.dumps(capture))
        else:
            subprocess.run(cmd, cwd=tmp, check=True)

if __name__ == "__main__":
    main()
