"""SSP1 plus two independent application witnesses for the service-load test."""
from hashlib import sha256
import struct

import schedule_trace as trace
import service_probe
import swd

CASE = "bench_service_load"
WITNESS = struct.Struct("<8I")


def check(valid, detail):
    if not valid:
        raise ValueError("service load: " + detail)


def validate(hardware, cfg):
    chip = hardware["mcu"]
    check(chip in service_probe.MODELS, "unsupported target")
    _, ram, hz = service_probe.MODELS[chip]
    check((hardware["board"], hardware["flash_bytes"], hardware["ram_bytes"], hardware["cpu_hz"])
          == ("SWD-HSI", 131072, ram, hz) and hardware.get("ram_bank", "Main") == "Main"
          and not any(hardware.get(k) for k in ("dcache", "icache", "sdram", "pins", "devices")),
          "unexpected board layout or pins")
    k = cfg["kernel"]
    check(cfg["name"] == CASE and cfg["mode"] == "Standard" and k["mpu"]
          and k["schedule_trace"] and k["enforce_permissions"] and k["recovery"]
          and not k.get("tickless") and k["tick_hz"] == 1000 and k["frame_ticks"] == 4,
          "unexpected kernel settings")
    tasks = [(a["name"], a["sources"], a["ram_bytes"], a["flash_bytes"], t["entry"],
              t["stack_bytes"], t.get("period_ticks", 0), t.get("deadline_ticks", 0))
             for a in cfg["apps"] for t in a["threads"]]
    check(tasks == [("updater", ["updater.rs"], 32768, 65536, "Updater_Run", 28672, 0, 0),
                    ("control", ["service_load.c"], 8192, 8192, "Control_Run", 2048, 4, 1)]
          and len(cfg["apps"]) == 2 and cfg["apps"][0]["libraries"] == ["update"]
          and not any(a.get("permissions") for a in cfg["apps"]), "invalid threads")
    windows = [(w["app"], w["start_ticks"], w["length_ticks"]) for w in cfg["windows"]]
    check(windows == [("control", 0, 1), ("updater", 1, 3)], "invalid time windows")


def addresses(out, folder, image):
    return (swd.application_symbol(out, folder, image, "updater", "UPDATE_REPORT", WITNESS.size),
            swd.application_symbol(out, folder, image, "control", "s_load_report", WITNESS.size))


def expected_sum(count):
    # Independent rolling mean, with zero-padding at startup. The input
    # repeats after 4096 steps. Bound decoder work even on a corrupt count.
    def output(n):
        return (sum((101 * i + 17) % 4096 for i in range(max(1, n-7), n+1)) + 4) // 8

    total = sum(output(i) for i in range(1, min(count, 7) + 1))
    cycles, end = divmod(max(0, count - 7), 4096)
    if cycles:
        total += cycles * sum(output(i) for i in range(8, 4104))
    return (total + sum(output(i) for i in range(8, 8 + end))) & 0xffffffff


def validate_reports(updater, control):
    check(len(updater) == len(control) == WITNESS.size, "incorrect status size")
    magic, error, heart, when, version, length, duration, commit = WITNESS.unpack(updater)
    check(magic == 0x53535531 and error == 0 and commit == heart > 0 and version == 4 and length == 16
          and 0 < duration < trace.CAPACITY and when >= duration + 1 + (heart-1) * 250,
          f"incomplete background task {WITNESS.unpack(updater)}")
    magic, error, n, begin, end, total, missed, commit = WITNESS.unpack(control)
    check(magic == 0x53534d31 and error == missed == 0 and n == commit > 256
          and begin == end == 4 * (n-1) and total == expected_sum(n) and -3 <= end-when <= 254,
          f"inconsistent controller {WITNESS.unpack(control)}")
    return dict(completed=n, last_release=begin, control_sum=total, missed=missed,
                check_ticks=duration, version=version, body_bytes=length, heartbeats=heart)


def classify(rows, *, simulated, duration=None):
    # Thread 0 is the background worker. Thread 1 finishes within its first
    # tick. A release at tick 4n must select the control thread immediately.
    busy, idle = [], []
    releases = 0
    for i, line in enumerate(rows, 1):
        tick, running, billed, following, flags, due, jobs, entry, chosen, _ = trace.ROW.unpack(bytes.fromhex(line))
        boundary = i % 4 == 0
        check(tick == i and running == billed and running in (0, trace.IDLE)
              and not flags and not due and jobs == (2 if boundary else 0)
              and ((boundary and following == 1) or (not boundary and following in (0, trace.IDLE)))
              and (i % 4 != 1 or running == trace.IDLE), f"unexpected dispatch at tick {i}")
        if not boundary:
            continue
        releases += 1
        if not simulated:
            cycles = (chosen - entry) & 0xffffffff
            check(cycles > 0, "stationary counter")
            if running == 0 and tick <= duration + 1:
                busy.append(cycles)
            elif running == trace.IDLE and tick > duration + 1:
                idle.append(cycles)
    if not simulated:
        check(releases == 256 and busy and idle and len(busy) + len(idle) == releases,
              "missing or ambiguous control releases")
    return dict(releases=releases, while_checking=trace.statistics(busy), after_check=trace.statistics(idle))


def analyze(raw, updater, control, hz):
    captured = trace.decode(raw, hz, 1000, 2)
    check(captured["complete"] and captured["counter_status"] == 1, "incomplete SSP1")
    status = validate_reports(updater, control)
    summary = classify(captured["rows_hex"], simulated=False, duration=status["check_ticks"])
    captured.update(test=CASE, result="PASS", background=status, response=summary,
                    updater_hex=updater.hex(), control_hex=control.hex(),
                    combined_sha256=sha256(raw + updater + control).hexdigest())
    return captured


def compare(folder, segments, hz):
    for i, (_, data) in enumerate(segments):
        check((folder / f"part{i}.bin").read_bytes() == data, "Flash differs from the checked ELF")
    return analyze((folder / "capture.bin").read_bytes(), (folder / "updater.bin").read_bytes(),
                   (folder / "control.bin").read_bytes(), hz)


def replay(data, hz):
    check(len(data["header_hex"]) == trace.HEAD.size * 2
          and len(data["rows_hex"]) == trace.CAPACITY
          and all(len(s) == 2 * trace.ROW.size for s in data["rows_hex"])
          and len(data["control_hex"]) == len(data["updater_hex"]) == WITNESS.size * 2,
          "invalid archive dimensions")
    raw = bytes.fromhex(data["header_hex"] + "".join(data["rows_hex"]))
    expected = analyze(raw, bytes.fromhex(data["updater_hex"]), bytes.fromhex(data["control_hex"]), hz)
    check(all(k in data and data[k] == value for k, value in expected.items())
          and data["systick_load"] == hz // 1000 - 1 and data["halted_for_sampling"]
          and data["hsi_field"] and data["matched_elf"] and data["cfsr"] == 0,
          "observation differs from raw capture")
    return expected
