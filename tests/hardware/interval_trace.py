"""Physical SSBT1 profiles for three existing pin-free Protected fixtures.

The workloads, functional assertions and uninstrumented firmware remain
separate. Timings here describe a build with the recorder enabled.
"""
from collections import Counter
import hashlib
import struct
import tomllib

import adc_window
import lock_recovery
import quota
import stepped
from quota import COUNT, LENGTH, MAGIC, MASK, METRICS, UNITS, require, words

FIXTURES = {
    "bench_lock_trace": (lock_recovery, "bench_lock_recovery"),
    "bench_io_trace": (stepped, "bench_stepped"),
    "bench_adc_trace": (adc_window, "bench_adc_window"),
}


def materialize(board, case, dest):
    name = "bench_" + case
    source, base = FIXTURES[name]
    source.materialize(board, dest)
    file = dest / "system.toml"
    text = file.read_text(encoding="ascii")
    require(text.count(base) == 1 and text.count("[kernel]") == 1, "unexpected workload")
    text = text.replace(base, name).replace("[kernel]", "[kernel]\nbudget_trace = true")
    file.write_text(text, encoding="ascii", newline="\n")
    validate_plan(tomllib.loads((dest / "hardware.toml").read_text(encoding="ascii")), tomllib.loads(text))
    return dest


def validate_plan(hw, system):
    source, base = FIXTURES[system["name"]]
    kernel = dict(system["kernel"])
    require(kernel.pop("budget_trace", None) is True, "trace must be enabled")
    source.validate_plan(hw, dict(system, kernel=kernel, name=base))


def reference(case, model):
    source, base = FIXTURES[case]
    text = ((source.SOURCE / "system.toml").read_text(encoding="ascii")
            if source is lock_recovery else source.system_source(stepped.NAMES[model]))
    config = tomllib.loads(text)
    require(config["name"] == base, "wrong source fixture")
    config["name"] = case
    config["kernel"]["budget_trace"] = True
    return config

def mask_summary(header, case, unit):
    require(words(header, 24) and header[:5] == [MAGIC, 1, COUNT, unit, COUNT]
            and header[8:10] == [0, 0] and header[22:] == [MAGIC ^ MASK, COUNT], "incomplete SSBT1")
    masks = {}
    for i, name in enumerate(METRICS):
        calls, peak = header[10 + i * 2:12 + i * 2]
        require((calls == peak == 0) or (0 < calls < MASK and 0 < peak < 1 << 31),
                "bad critical-section aggregate")
        masks[name] = dict(calls=calls, peak=peak if calls else None)
    required = ["svc", "systick", "pendsv"]
    if case == "bench_lock_trace":
        required.append("fault")
    if case == "bench_io_trace":
        required.append("external")
    require(all(masks[name]["calls"] for name in required), "missing exception samples")
    require(masks["compare"]["calls"] == 0 and
            (case == "bench_lock_trace" or masks["fault"]["calls"] == 0),
            "unexpected budget IRQ or fault")
    return masks


def stats(values):
    if not values:
        return None
    return dict(count=len(values), minimum=min(values), maximum=max(values))


def analyze(header, rows, case, model):
    unit = UNITS[model]
    cfg = reference(case, model)
    frame = cfg["kernel"]["frame_ticks"]
    apps = cfg["apps"]
    threads = [(i, t) for i, a in enumerate(apps) for t in a["threads"]]
    require(all(r["replenish_ticks"] == frame for r in apps + [t for _, t in threads]),
            "requires synchronous replenishment")
    masks = mask_summary(header, case, unit)
    require(len(rows) == COUNT and 0 < header[6] < (1 << 31), "missing intervals or clock samples")
    epoch = -1
    last = None
    totals = [0] * len(apps)
    started = {}
    faults = {}
    elapsed = 0
    causes = Counter()
    owners = Counter()
    for i, row in enumerate(rows):
        require(words(row, 8), "invalid dispatch row")
        tick, flags, start, end, grant, frac, shared, total = row
        tid, app, why, event = flags.to_bytes(4, "little")
        require(tid < len(threads) and threads[tid][0] == app and why in (1, 2, 4) and event == 0,
                f"unexpected owner or budget exhaustion at {i}")
        period, phase = divmod(tick, frame)
        require(any(w["app"] == apps[app]["name"] and
                    0 <= phase - w["start_ticks"] < w["length_ticks"] for w in cfg["windows"]),
                f"outside owner window at {i}")
        if last is None:
            require(tick == 0 and app == 0, "missing first dispatch")
        else:
            previous, old_end = last
            gap = (start - old_end) & MASK
            require(previous <= tick <= previous + frame and 0 < gap < (frame + 4) * unit,
                    f"overlap, out-of-order or skipped frame at {i}")
            elapsed += gap
        if epoch != period:
            require(period == epoch + 1, "unexpected replenishment")
            epoch = period
            used = [0] * len(threads)
            group = [0] * len(apps)
        if case == "bench_lock_trace" and app == 0:
            require(period != 2, "worker ran during full stopped frame")
        started.setdefault((period, app), elapsed)
        dt = (end - start) & MASK
        ceiling = min(threads[tid][1]["budget_ticks"] * unit - used[tid],
                      apps[app]["budget_ticks"] * unit - group[app])
        require(0 < dt < grant == ceiling, f"incorrect grant at {i}")
        used[tid] += dt
        group[app] += dt
        totals[app] += dt
        elapsed += dt
        require(used[tid] % unit == frac and group[app] % unit == shared and
                totals[app] & MASK == total, f"incorrect accounting at {i}")
        if why == 4:
            require(case == "bench_lock_trace" and tid == 2 and period not in faults,
                    "unexpected fault source")
            faults[period] = elapsed
        elif app == 0:
            require(period not in faults, "worker resumed before next frame")
        causes[why] += 1
        owners[tid] += 1
        last = (tick, end)
    require(last[1] == header[7] and epoch >= 2 and len(owners) == len(threads), "incomplete history")
    # Only complete frames. Hardware probes stop at the 512th settlement.
    to_peer, to_restart, period_error = [], [], []
    for n in range(epoch):
        for app in range(len(apps)):
            if case == "bench_lock_trace" and n == 2 and app == 0:
                continue
            require((n, app) in started, "missing application slot")
            if (n + 1, app) in started:
                period_error.append(abs(started[n + 1, app] - started[n, app] - frame * unit))
    # stand/lock_recovery/stand_plan.h counts frames from 1, epochs from 0.
    # Second frame UDF, third frame stopped, fourth frame restarted.
    if case == "bench_lock_trace":
        require(epoch >= 4 and set(faults) == {1} and (2, 0) not in started,
                "expected exactly one owner fault and a whole stopped window")
        require(faults[1] < started[1, 1] < started[1, 2] < started[2, 1] <
                started[2, 2] < started[3, 0], "missing isolation or restart witness")
        to_peer.append(started[1, 1] - faults[1])
        to_restart.append(started[3, 0] - faults[1])
    # The last handler is still in flight at the freeze point.
    last_fault = int(rows[-1][1] >> 16 == 4)
    require(masks["fault"]["calls"] == len(faults) - last_fault, "fault count mismatch")
    return dict(intervals=len(rows), complete_frames=epoch, unit=unit, masked=masks,
                switches=causes[1], ticks=causes[2], faults=causes[4],
                dispatches=[owners[t] for t in range(len(threads))], charged=totals,
                fault_to_peer=stats(to_peer), fault_to_worker=stats(to_restart),
                first_dispatch_period_error=stats(period_error),
                wall_delay_peak=header[6], coalesced_ticks=header[5],
                proven_stop_bound=None, numerical_wcet=None)


def replay(result, model, segments, system):
    case = result["test"]
    source, original = FIXTURES[case]
    require(system == reference(case, model), "trace configuration changed")
    base = dict(result, test=original)
    if source is lock_recovery:
        source.replay(base, model, segments)
        fault_rows = [r for r in result["trace"]["rows"] if len(r) == 8 and (r[1] >> 16) & 255 == 4]
        require(len(fault_rows) == 1 and fault_rows[0][0] == result["events"][0]["tick"],
                "fault tick differs from independent supervisor")
    else:
        source.replay(base, model)
    trace = result["trace"]
    header, rows = trace["header"], trace["rows"]
    require(trace["summary"] == analyze(header, rows, case, model), "wrong timing summary")
    require(hashlib.sha256(quota.trace_bytes(header, rows)).hexdigest() == trace["sha256"],
            "SSBT1 digest mismatch")


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check):
    source, original = FIXTURES[case]
    capture = image["budget_trace"]
    result = source.observe(serial, model, out, folder, image, ranges, original, seconds, halt_check,
                            frozen_trace=(capture["address"], LENGTH))
    raw = (folder / "sample0.bin").read_bytes()
    require(len(raw) == LENGTH and raw == (folder / "sample1.bin").read_bytes(), "incomplete frozen copy")
    header = list(struct.unpack_from("<24I", raw))
    rows = [list(row) for row in struct.iter_unpack("<8I", raw[96:])]
    result["test"] = case
    result["trace"] = dict(header=header, rows=rows, sha256=hashlib.sha256(raw).hexdigest(),
                           summary=analyze(header, rows, case, model))
    replay(result, model, [(hex(a), len(d)) for a, d in ranges], reference(case, model))
    return result
