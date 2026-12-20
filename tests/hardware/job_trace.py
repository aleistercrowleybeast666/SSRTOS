"""SSJ1 job samples. Never infer bounds on execution time from this capture."""
from hashlib import sha256
import struct

from schedule_trace import statistics

HEAD = struct.Struct("<4s7I")
ROW = struct.Struct("<11I")
CAPACITY = 64
LENGTH = HEAD.size + CAPACITY * ROW.size
MOD = 1 << 32


def decode(data, hz, tick_hz, threads, *, demo=False):
    if (len(data) != LENGTH or not 1 <= threads <= 32 or not 0 < tick_hz <= hz
            or hz % tick_hz or not 1 <= hz // tick_hz <= 0x1000000):
        raise ValueError("invalid SSJ1 length or clock plan")
    magic, version, status, rate, reload, actors, count, invalid = HEAD.unpack_from(data)
    if (magic, version, status, rate, reload, actors, count, invalid) != (
            b"SSJ1", 1, 1, hz, hz // tick_hz, threads, CAPACITY, 0):
        raise ValueError("unavailable, incomplete or invalid SSJ1 capture")
    if demo and (threads != 2 or tick_hz != 500):
        raise ValueError("wrong job fixture")
    rows = []
    previous = None
    raw = []
    for i in range(count):
        pos = HEAD.size + i * ROW.size
        raw.append(data[pos:pos+ROW.size].hex())
        (thread, first, last, start, before, after, dispatches, calls, service_sum,
         max_service, initial) = ROW.unpack_from(data, pos)
        ticks = (last-first) % MOD
        run = (after-start) % MOD
        until = (before-start) % MOD
        completion = (after-before) % MOD
        if (thread >= threads or dispatches == 0 or calls == 0 or
                not 0 < until < run < MOD//2 or completion != run-until
                or ticks >= (0x7fffffff // reload)-1 or not 0 < completion <= max_service <= service_sum <= run
                or not calls <= service_sum <= max_service*calls
                or (calls == 1 and service_sum != completion)
                or (calls > 1 and service_sum <= completion)
                or (previous is not None and (last-previous) % MOD >= MOD//2)):
            raise ValueError("inconsistent job timing or counters")
        if calls <= 4 and initial >> (8*(calls-1)) != 64:
            raise ValueError("missing completion service")
        previous = last
        if demo:
            base = i//2 * 40
            if (thread != i%2 or (calls, initial) != ((2, 0x4041), (3, 0x404101))[thread]
                    or not base <= first <= last < base + (30, 32)[thread]):
                raise ValueError("unexpected release, completion order or SVC sequence")
        rows.append(dict(thread=thread, dispatches=dispatches, ticks=ticks, calls=calls,
                         elapsed_cycles=run, to_completion_entry=until, completion_body=completion,
                         syscall_bodies=service_sum, largest_syscall_body=max_service))
    groups = []
    for thread in range(threads):
        selected = [row for row in rows if row["thread"] == thread]
        if not selected:
            continue
        uninterrupted = [row for row in selected if row["dispatches"] == 1 and not row["ticks"]]
        summary = {k: statistics([r[k] for r in selected]) for k in
                   ("elapsed_cycles", "to_completion_entry", "completion_body",
                    "syscall_bodies", "largest_syscall_body")}
        groups.append(dict(thread=thread, jobs=len(selected),
                           first_elapsed=selected[0]["elapsed_cycles"],
                           later_elapsed=statistics([r["elapsed_cycles"] for r in selected[1:]]),
                           one_dispatch_same_tick=statistics([r["elapsed_cycles"] for r in uninterrupted]),
                           redispatched=sum(r["dispatches"] > 1 for r in selected),
                           crossed_tick=sum(r["ticks"] > 0 for r in selected), **summary))
    result = dict(format="SSJ1", simulated=False, count=count, threads=actors, frequency_hz=hz,
                  tick_hz=tick_hz, cycles_per_tick=reload, grouped=groups, header_hex=data[:HEAD.size].hex(),
                  rows_hex=raw, raw_sha256=sha256(data).hexdigest(), frequency_measured=False,
                  physical_wcet_proven=False, includes_preemption=True, result="PASS")
    if demo:
        result.update(test="bench_jobs", period_ticks=40, frames=32)
    return result


def compare(folder, segments, hardware, system):
    for index, (_, data) in enumerate(segments):
        if (folder / f"part{index}.bin").read_bytes() != data:
            raise ValueError("target image differs from the verified ELF")
    return decode((folder / "capture.bin").read_bytes(), hardware["cpu_hz"],
                  system["kernel"]["tick_hz"], sum(len(app["threads"]) for app in system["apps"]),
                  demo=system["name"] == "bench_jobs")


def replay(result, hz):
    # Python numeric equality alone can mistake an integer for a Boolean.
    if (result.get("physical_wcet_proven") is not False or result.get("frequency_measured") is not False
            or result.get("physical_wcet_status", "UNKNOWN") != "UNKNOWN"):
        raise ValueError("SSJ1 supplies neither a physical bound nor a measured clock")
    if len(result["rows_hex"]) != CAPACITY or len(result["header_hex"]) != 2 * HEAD.size:
        raise ValueError("incomplete archived SSJ1 capture")
    if any(len(line) != 2 * ROW.size for line in result["rows_hex"]):
        raise ValueError("wrong SSJ1 record length")
    data = bytes.fromhex(result["header_hex"] + "".join(result["rows_hex"]))
    checked = decode(data, hz, 500, 2, demo=True)
    if any(result.get(key) != value or key not in result for key, value in checked.items()):
        raise ValueError("archived SSJ1 summary differs from raw data")
    return checked
