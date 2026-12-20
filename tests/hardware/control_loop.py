"""Cross-check the 1 kHz software plant, PI state and all 64 SSJ1 records."""
from datetime import datetime
from hashlib import sha256
import struct

import job_trace
import service_probe
import swd
from schedule_trace import statistics

CASE = "bench_control_loop"
REPORT = struct.Struct("<8I")
MASK = (1 << 32) - 1


def check(condition, detail):
    if not condition:
        raise ValueError("control loop: " + detail)


def validate(hw, cfg):
    model = hw["mcu"]
    check(model in service_probe.MODELS, "unsupported chip")
    _, ram, hz = service_probe.MODELS[model]
    check((hw["board"], hw["flash_bytes"], hw["ram_bytes"], hw["cpu_hz"]) ==
          ("SWD-HSI", 131072, ram, hz) and not any(hw.get(k) for k in
          ("pins", "devices", "dcache", "icache", "sdram")), "unexpected hardware")
    k = cfg["kernel"]
    check(cfg["name"] == CASE and cfg["mode"] == "Standard" and k["job_trace"] and k["mpu"]
          and k["enforce_permissions"] and (k["tick_hz"], k["frame_ticks"]) == (2000, 2)
          and not k.get("tickless") and not k.get("recovery"), "wrong sampling configuration")
    check(cfg["services"]["watchdog_ticks"] == 6 and cfg["services"]["watchdog_apps"] == ["control"],
          "wrong watchdog")
    threads = [(a["name"], a["sources"], t["entry"], t["period_ticks"], t["deadline_ticks"])
               for a in cfg["apps"] for t in a["threads"]]
    check(len(cfg["apps"]) == 2 and not any(a.get("permissions") for a in cfg["apps"])
          and threads == [("plant", ["plant.c"], "Plant_Run", 2, 1),
                          ("control", ["control.c"], "Control_Run", 2, 2)], "wrong tasks")
    check([(w["app"], w["start_ticks"], w["length_ticks"]) for w in cfg["windows"]] ==
          [("plant", 0, 1), ("control", 1, 1)], "invalid windows")
    check([(r["from"], r["to"], r["channel"], r["capacity"], r["max_age_ticks"])
           for r in cfg["connections"]] == [
               ("plant.sample", "control.feedback", "State", 1, 1),
               ("control.command", "plant.previous", "State", 1, 1)], "wrong feedback paths")


def addresses(out, folder, image):
    return (swd.application_symbol(out, folder, image, "plant", "s_plant_failure", 4),
            swd.application_symbol(out, folder, image, "control", "s_control_failure", 4),
            swd.application_symbol(out, folder, image, "control", "s_control_report", 2 * REPORT.size))


def reference(n):
    """Independent integer simulation. Skip complete cycles only after state repeats."""
    check(0 < n <= MASK, "invalid number of control periods")
    pos = cmd = integral = checksum = limited = i = 0
    seen = {}
    while i < n:
        if i % 64 == 0:
            state = pos, cmd, integral
            if state in seen:
                old, total, clips = seen[state]
                repeat = (n - i) // (i - old)
                checksum += repeat * (checksum - total)
                limited += repeat * (limited - clips)
                i += repeat * (i - old)
                if i == n:
                    break
            else:
                seen[state] = i, checksum, limited
        pos = (pos * 7 + cmd + 4) // 8
        target = (3072, 1024)[(i // 32) % 2]
        error = target - pos
        integral = max(0, min(32760, integral + error))
        raw = 2 * error + integral // 8
        cmd = max(0, min(4095, raw))
        limited += int(cmd != raw)
        checksum += pos | (cmd << 12)
        i += 1
    return n, pos, cmd, integral, checksum & MASK, limited, (n * 2 - 2) & MASK, n


def history(raw):
    check(len(raw) == 8 + 2 * REPORT.size, "incomplete controller or failure flags")
    plant, control = struct.unpack_from("<II", raw)
    check(plant == control == 0, f"plant failure {plant}, controller failure {control}")
    records = list(REPORT.iter_unpack(raw[8:]))
    current = []
    for slot, row in enumerate(records):
        check(row[0] >= 128 and row[0] % 2 == slot, "short or misplaced history")
        if row[0] == row[-1]:
            check(reference(row[0]) == row, "controller state or cumulative output mismatch")
            current.append(row)
        else:
            check(row[0] - row[-1] == 2 and row[0] > records[1-slot][0], "torn report")
    check(current and abs(records[0][0] - records[1][0]) == 1, "nonconsecutive reports")
    rounds, reading, output, integral, checksum, limited, tick, _ = max(current)
    return dict(rounds=rounds, sample=reading, command=output, integral=integral,
                checksum=checksum, limited=limited, sample_tick=tick, complete=len(current))


def summarize(capture, raw, hz):
    check(capture["count"] == 64 and len(capture["rows_hex"]) == 64, "wrong number of jobs")
    state = history(raw)
    elapsed = []
    per_job = job_trace.ROW.unpack(bytes.fromhex(capture["rows_hex"][0]))[6]
    check(per_job in (1, 2), "unexpected initial dispatch count")
    for i, row in enumerate(capture["rows_hex"]):
        ident, first, last, start, _, end, dispatches, calls, _, _, ops = job_trace.ROW.unpack(bytes.fromhex(row))
        expected = (2, 0x4028) if i == 0 else ((3, 0x402829) if i % 2 == 0 else (4, 0x406b2829))
        check((ident, first, last, dispatches, calls, ops) == (i % 2, i, i, per_job, *expected),
              f"job {i} ordering, period or system calls, observed "
              f"{ident}/{first}/{last}/{dispatches}/{calls}/{ops:#x}")
        check(0 < ((end - start) & MASK) < hz // 2000, f"job {i} outside its window")
        if i % 2 == 0:
            began = start
        else:
            cycles = (end - began) & MASK
            check(0 < cycles < hz // 1000, "inconsistent frame")
            elapsed.append(cycles)
    return dict(test=CASE, frames=32, period_ticks=2, dispatches_per_job=per_job,
                controller=state, state_hex=raw.hex(),
                sample_to_completion=statistics(elapsed), state_sha256=sha256(raw).hexdigest())


def observe(folder, capture, image, hz):
    raw = b"".join((folder / fn).read_bytes() for fn in ("plant-fault.bin", "control-fault.bin", "loop.bin"))
    layout = image["job_trace"]
    capture.update(summarize(capture, raw, hz), flash_programmed=image["flash"]["programmed_bytes"],
                   ram_reserved=image["ram"]["loaded_or_reserved"],
                   trace_reserved=layout["bytes"] + layout["pending_bytes"],
                   apps={a["name"]: a["bin_sha256"] for a in image["applications"]})


def progress(before, after):
    """Relate two individually replayed snapshots without counting frozen jobs twice."""
    for field in ("model", "board", "elf", "apps", "raw_sha256"):
        check(before[field] == after[field], f"changed {field} between reads")
    times = []
    for observation in (before, after):
        stamp = observation["observed_utc"]
        check(stamp.endswith("Z"), "missing UTC timestamp")
        times.append(datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
    seconds = int((times[1] - times[0]).total_seconds())
    delta = after["controller"]["rounds"] - before["controller"]["rounds"]
    check(seconds > 0 and delta > 0, "no forward progress between reads")
    return seconds, delta


def replay(data, hz):
    check(len(data["rows_hex"]) == 64 and len(data["header_hex"]) == 64
          and all(len(r) == 2 * job_trace.ROW.size for r in data["rows_hex"])
          and len(data["state_hex"]) == 144, "unexpected record length")
    blob = bytes.fromhex(data["header_hex"] + "".join(data["rows_hex"]))
    result = job_trace.decode(blob, hz, 2000, 2)
    result.update(summarize(result, bytes.fromhex(data["state_hex"]), hz))
    check(all(k in data and data[k] == v for k, v in result.items()), "summary differs from raw data")
    return result
