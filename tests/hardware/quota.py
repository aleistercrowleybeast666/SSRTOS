"""Recalculate the complete first 512 Protected dispatch intervals.

Each record is eight little-endian u32s, with a 24-word immutable header.
See docs/TIME_PROTECTION.md. This decoder has no scheduler implementation
dependency. The half-tick excess test is a local acceptance criterion,
not a WCET claim. All sampling code is off the application execution path.
"""
from collections import Counter
import hashlib
import clock_bench
import struct

MAGIC = 0x53534254
COUNT = 512
LENGTH = (24 + COUNT * 8) * 4
MASK = 0xffffffff
WORD_COUNT = 39
UNITS = {"STM32F407VET6": 32000, "STM32G474RCT6": 32000, "STM32G474RET6": 32000, "STM32H743ZIT6": 128000}
METRICS = ("svc", "systick", "pendsv", "compare", "fault", "external")
EVENT_KEYS = ("kind", "app", "thread", "generation", "tick", "pc", "sp", "status",
              "address", "exception_return")
THREAD_BUDGET = (1, 6, 3, 12)
APP_BUDGET = (3, 6, 14)
APP = (0, 0, 1, 2)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def words(row, count):
    return len(row) == count and all(type(v) is int and 0 <= v <= MASK for v in row)


def analyze(header, rows, model, pll=None):
    unit = pll.counter // 500 if pll else UNITS[model]
    require(words(header, 24) and header[:5] == [MAGIC, 1, COUNT, unit, COUNT]
            and header[22:] == [MAGIC ^ MASK, COUNT] and header[8:10] == [0, 0]
            and len(rows) == COUNT, "incomplete SSBT1 trace")
    masks = {k: {"calls": header[10 + 2 * i], "peak": header[11 + 2 * i]}
             for i, k in enumerate(METRICS)}
    for metric, values in masks.items():
        enabled = metric in ("svc", "systick", "pendsv", "compare")
        require((0 < values["calls"] and 0 < values["peak"] < unit) if enabled else
                (values["calls"] == values["peak"] == 0), "unexpected mask metric " + metric)
    require(header[5] == 0 and 0 < header[6] < unit, "late periodic clock")
    previous = None
    epochs = set()
    progress = Counter()
    causes = Counter()
    lifetime = [0] * 3
    lifetime_threads = [0] * 4
    peaks = [0] * 4
    grants = [0] * 3
    app_peaks = [0] * 3
    per_tick = Counter()
    same_tick_changes = 0
    cross_thread_gaps = []
    dispatch = Counter()
    expiries = []
    for index, row in enumerate(rows):
        require(words(row, 8), "malformed dispatch")
        tick, flags, start, end, grant, fraction, shared, total = row
        thread, app, why, event = ((flags >> shift) & 255 for shift in (0, 8, 16, 24))
        require(thread < 4 and app == APP[thread] and why in (1, 2, 3), "invalid dispatch owner")
        epoch, phase = divmod(tick, 100)
        require(app == (0 if phase < 60 else 1 if phase < 80 else 2), "window violation")
        if previous is None:
            require(tick == 0, "missing initial dispatch")
        else:
            before, old, old_end = previous
            gap = (start - old_end) & MASK
            require(before <= tick <= before + 100 and 0 < gap < 102 * unit,
                    "out of order or overlapping dispatch")
            if thread < 2 and old < 2 and old != thread and tick == before:
                same_tick_changes += 1
                cross_thread_gaps.append(gap)
        if epoch not in epochs:
            require(epoch == len(epochs), "unobserved replenishment")
            epochs.add(epoch)
            used = [0] * 4
            consumed = [0] * 3
        t_left = THREAD_BUDGET[thread] * unit - used[thread]
        a_left = APP_BUDGET[app] * unit - consumed[app]
        dt = (end - start) & MASK
        require(0 < dt < 2 * unit and grant == min(t_left, a_left) > 0,
                f"incorrect debit or grant in interval {index}")
        flags_expected = int(dt >= t_left) | (int(dt >= a_left) << 1)
        require(event == flags_expected and (why != 3 or dt >= grant), "unexpected compare/expiry")
        used[thread] += dt
        consumed[app] += dt
        lifetime[app] += dt
        lifetime_threads[thread] += dt
        require(used[thread] % unit == fraction and consumed[app] % unit == shared
                and lifetime[app] & MASK == total, "counter, fractional carry or owner mismatch")
        peaks[thread] = max(peaks[thread], dt - t_left)
        app_peaks[app] = max(app_peaks[app], dt - a_left)
        if event:
            expected = {(0, 1), (1, 2), (2, 1)}
            require((thread, event) in expected, "unexpected exhausted account")
            progress[epoch, thread] += 1
            grants[thread] += 1
            expiries.append((thread, why, dt - grant))
        if app == 0:
            per_tick[tick] += 1
        dispatch[thread] += 1
        causes[why] += 1
        previous = tick, thread, end
    require(header[7] == previous[2], "trace terminator")
    require(all(n > 0 for n in grants) and any(t == 2 and reason == 3 for t, reason, _ in expiries),
            "missing thread, shared or non-cooperative hardware expiry")
    require(all(progress[epoch, thread] == 1 for epoch in range(len(epochs)-1) for thread in range(3)),
            "missed expiry in a complete period")
    require(min(dispatch.values()) > 0 and len(dispatch) == 4 and same_tick_changes >= 2,
            "insufficient rapid switching or supervisor activity")
    require(max(peaks + app_peaks) * 2 < unit, "observed excess reached half a tick")
    require(lifetime[0] == lifetime_threads[0] + lifetime_threads[1], "lost or duplicate shared supply")
    units = (dict(counts_per_tick=unit, counter_hz=pll.counter, cpu_cycles_per_tick=pll.cpu // 500)
             if pll else dict(cycles_per_tick=unit))
    return dict(intervals=COUNT, **units, partial_last_frame_included=True,
                thread_counts=lifetime_threads, app_counts=lifetime, thread_peak_excess=peaks,
                app_peak_excess=app_peaks, app_stop_events=grants[1], thread_stop_events=grants[0]+grants[2],
                dispatcher_intervals=[dispatch[t] for t in range(4)],
                max_pair_intervals_per_tick=max(per_tick.values()), changes_inside_tick=same_tick_changes,
                switch_gap_min=min(cross_thread_gaps), switch_gap_max=max(cross_thread_gaps),
                observed_peak_excess=max(peaks + app_peaks), wall_delay_peak=header[6],
                coalesced_ticks=header[5], masked=masks,
                compare_expirations=causes[3], switch_settlements=causes[1], tick_settlements=causes[2],
                numerical_wcet=None, proven_stop_bound=None)


def trace_bytes(header, rows):
    return struct.pack("<24I", *header) + b"".join(struct.pack("<8I", *r) for r in rows)


def trace_from(raw, model, pll=None):
    require(len(raw) == LENGTH, "SSBT1 length")
    header = list(struct.unpack_from("<24I", raw))
    rows = [list(r) for r in struct.iter_unpack("<8I", raw[96:])]
    return {"header": header, "rows": rows, "sha256": hashlib.sha256(raw).hexdigest(),
            "summary": analyze(header, rows, model, pll)}

def check_events(events, round_number, loads, ranges=False):
    require(len(events) == 3, "missing budget fault")
    for event, (kind, app, tid, low, limit) in zip(
            events, ((128, 1, 2, 60, 80), (129, 0, 1, 0, 60), (128, 0, 0, 0, 60))):
        require(set(event) == set(EVENT_KEYS) and words(list(event.values()), 10), "malformed fault")
        require((event["kind"], event["app"], event["thread"], event["generation"]) ==
                (kind, app, tid, 1) and event["status"] == event["address"] == 0
                and event["exception_return"] in (0xfffffffd, 0xffffffed) and event["sp"] % 4 == 0,
                "wrong expiry owner")
        require(low <= event["tick"] - (round_number-1)*100 < limit, "stale expiry")
        if ranges:
            start = 0x08020000 - 8192 * (app + 1)
            require(0 < loads.get(start, 0) <= 8192 and start <= event["pc"] < start + loads[start],
                    "missing or unrelated owner program range")
        else:
            require(any(s["flags"] & 1 and s["vma"] <= event["pc"] < s["vma"] + s["file_bytes"]
                        for s in loads[app]["segments"]), "PC outside owner text")
    require(events[0]["tick"] > events[1]["tick"] >= events[2]["tick"], "expiry order")


def snapshots(groups, image):
    pair = []
    for group in groups:
        last = None
        for row in group:
            require(words(row, WORD_COUNT), "bad quota publication width")
            magic, version, failure, n, tick, records, scenario, commit = row[:8]
            require((magic, version, failure, records, scenario) == (0x53535131, 1, 0, 3, 8),
                    f"worker progress error {row[:8]}")
            if commit != n or not n or row[-1] != n:
                continue
            events = [dict(zip(EVENT_KEYS, row[i:i+10], strict=True)) for i in (8, 18, 28)]
            check_events(events, n, image["applications"])
            if last and last["rounds"] > n:
                raise ValueError("supervisor regressed")
            last = dict(rounds=n, ticks=tick, events=events)
        require(last is not None, "torn quota snapshot group")
        pair.append(last)
    return pair


def replay(result, model, segments):
    pll = clock_bench.confirmed(result, model)
    reload = (pll.cpu // 500 if pll else UNITS[model]) - 1
    require(result["test"] == "bench_quota" and result["systick_load"] == reload
            and result["matched_elf"] and result["cfsr"] == 0 and result["vtor"] == "0x8000000"
            and result["result"] == "PASS" and result["frequency_measured"] is False, "identity")
    trace = result["trace"]
    require(trace["summary"] == analyze(trace["header"], trace["rows"], model, pll),
            "summary disagrees with intervals")
    require(trace["sha256"] == hashlib.sha256(trace_bytes(trace["header"], trace["rows"])).hexdigest(),
            "trace no longer matches SWD hash")
    first, second = result["snapshots"]
    require(first["rounds"] >= 2 and result["events"] == second["events"], "quota history")
    for snap in (first, second):
        n, tick = snap["rounds"], snap["ticks"]
        require(words([n, tick], 2) and 80 <= tick - 100 * (n - 1) < 100, "wrong supervisor slot")
        check_events(snap["events"], n, {int(addr, 16): size for addr, size in segments}, True)
    change = {k: second[k] - first[k] for k in ("rounds", "ticks")}
    require(change == result["delta"] and all(0 < n < 1 << 31 for n in change.values()),
            "supervisor did not progress")


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check):
    import swd
    require(case == "bench_quota" and model in UNITS, "wrong fixture")
    address = swd.application_symbol(out, folder, image, "supervisor", "s_bench_report", WORD_COUNT * 4)
    trace = image["budget_trace"]
    pll = clock_bench.profile(model, image)
    info, groups = swd.read_status(serial, model, address, WORD_COUNT, seconds, ranges, folder, halt_check,
                                   phase_scan=True, pll=pll, frozen_trace=(trace["address"], LENGTH))
    raw = (folder / "sample0.bin").read_bytes()
    require(raw == (folder / "sample1.bin").read_bytes(), "two SSBT1 reads disagree")
    captured = trace_from(raw, model, pll)
    captured["read_while_halted"] = halt_check
    pair = snapshots(groups, image)
    delta = {k: pair[1][k] - pair[0][k] for k in ("rounds", "ticks")}
    result = dict(info, test=case, interval_s=seconds, result="PASS", frequency_measured=False,
                  trace=captured, snapshots=pair, events=pair[1]["events"], status_address=hex(address),
                  delta=delta, monitored="first 512 dispatches, subsequent independent supervisor slots")
    replay(result, model, [(hex(a), len(b)) for a, b in ranges])
    return result
