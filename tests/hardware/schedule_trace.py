"""Decode the bounded SSP1 kernel schedule capture. No debug probe I/O."""
from collections import Counter
from hashlib import sha256
import struct

HEAD = struct.Struct("<4s7I")
ROW = struct.Struct("<I4B5I")
CAPACITY = 1024
LENGTH = HEAD.size + CAPACITY * ROW.size
IDLE = 255
# SSPartition.lean checks probeEight. The host tests also re-evaluate the
# definition against this constant with Lean before accepting a record.
PARTITION = bytes([0, 20, 41, 3, 2, 2, 2, 202])


def statistics(values):
    data = sorted(values)
    if not data:
        return None
    return dict(count=len(data), minimum=data[0], median_low=data[(len(data)-1)//2],
                p99=data[(len(data)*99-1)//100], maximum=data[-1])


def decode(data, hz, tick_hz, threads, *, simulated=False, partition=False):
    if len(data) != LENGTH or not (1 <= threads <= 32 and hz > 0 and 0 < tick_hz <= hz):
        raise ValueError("invalid SSP1 length or target")
    magic, version, clock, frequency, period, actors, count, state = HEAD.unpack_from(data)
    if ((magic, version, frequency, period, actors) != (b"SSP1", 1, hz, hz // tick_hz, threads)
            or period > 0x1000000 or not 0 < count <= CAPACITY):
        raise ValueError("unexpected schedule header or an empty trace")
    if state not in (0, 1) or (count == CAPACITY and state):
        raise ValueError("trace lost a dispatch, or has invalid commit state")
    if (simulated and clock != 4) or (not simulated and clock not in (1, 2, 3)):
        raise ValueError("unexpected cycle counter state")
    if partition and (count != CAPACITY or threads != 3 or tick_hz != 500
                      or (not simulated and clock != 1)):
        raise ValueError("partition bench requires a full capture and a usable clock")
    if any(data[HEAD.size + (count + state) * ROW.size:]):
        raise ValueError("data beyond the last commit")
    limit = (1 << threads) - 1
    charges = Counter()
    delays, dispatch, on_limit, between = [], [], [], []
    misses = releases = stops = switches = 0
    trace = bytearray()
    last_entry = last_worker = None
    lines = []
    for i in range(count):
        offset = HEAD.size + i * ROW.size
        tick, running, billed, following, flags, due, jobs, entry, chosen, val = ROW.unpack_from(data, offset)
        if (tick != i+1 or val >= period or flags > 3 or (due | jobs) & ~limit
                or any(t != IDLE and t >= threads for t in (running, billed, following))
                or billed not in (IDLE, running) or (billed == IDLE and flags)):
            raise ValueError(f"invalid schedule counters at record {i}")
        if clock != 1 and (entry or chosen):
            raise ValueError("cycle stamps claimed without a working DWT")
        if clock == 1:
            difference = (chosen - entry) & 0xffffffff
            if difference == 0:
                raise ValueError("stationary counter during dispatch")
            dispatch.append(difference)
            if flags:
                on_limit.append(difference)
            # A second SysTick reload cannot be inferred from VAL alone.
            delays.append(0 if val == 0 else period - val)
            # WFI may gate the core counter, so exclude idle intervals.
            if last_entry is not None and last_worker == running and running != IDLE:
                between.append((entry - last_entry) & 0xffffffff)
        if partition:
            current = 3 if running == IDLE else running
            expected_next = PARTITION[(i+1) % 8] & 3
            if (running != billed or following != (IDLE if expected_next == 3 else expected_next)
                    or jobs != (7 if (i+1) % 8 == 0 else 0) or due > 7):
                raise ValueError(f"unexpected dispatch or release at tick {tick}")
            code = current + flags * 4 + due * 16 + int(bool(jobs)) * 128
            if code != PARTITION[i % 8]:
                raise ValueError(f"partition trace differs at tick {tick}")
            trace.append(code)
        last_entry, last_worker = entry, following
        charges["idle_or_uncharged" if billed == IDLE else str(billed)] += 1
        misses += due.bit_count()
        releases += jobs.bit_count()
        stops += int(bool(flags))
        switches += int(running != following)
        lines.append(data[offset:offset+ROW.size].hex())
    result = dict(format="SSP1", simulated=simulated, counter_status=clock, frequency_hz=hz,
                  tick_hz=tick_hz, cycles_per_tick=period, count=count, capacity=CAPACITY,
                  complete=count == CAPACITY, pending=bool(state), threads=threads,
                  charges=dict(charges), deadline_events=misses, released_jobs=releases,
                  exhaustion_events=stops, tick_switches=switches,
                  sampled_phase_modulo=statistics(delays), entry_to_dispatch=statistics(dispatch),
                  limit_entry_to_dispatch=statistics(on_limit), active_tick_intervals=statistics(between),
                  proves_wcet=False, raw_sha256=sha256(data).hexdigest(),
                  header_hex=data[:HEAD.size].hex(), rows_hex=lines)
    # Only the fixed fixture has a pass/fail oracle. An arbitrary client
    # capture merely summarizes the committed prefix.
    if partition:
        result.update(test="bench_partition", result="PASS", frames=count//8,
                      event_hex=trace.hex(), event_sha256=sha256(trace).hexdigest())
    return result


def compare(folder, segments, hardware, system):
    for index, (_, data) in enumerate(segments):
        if (folder / f"part{index}.bin").read_bytes() != data:
            raise ValueError("target image differs from the verified ELF")
    return decode((folder / "capture.bin").read_bytes(), hardware["cpu_hz"],
                  system["kernel"]["tick_hz"],
                  sum(len(app["threads"]) + (app.get("dynamic") or {}).get("threads", 0)
                      for app in system["apps"]),
                  partition=system["name"] == "bench_partition")


def replay(result, hz, *, simulated):
    """Check the decoded observation against every archived raw byte."""
    if len(result["rows_hex"]) != CAPACITY or len(result["header_hex"]) != 2 * HEAD.size:
        raise ValueError("incomplete archived SSP1 record")
    if any(len(line) != 2 * ROW.size for line in result["rows_hex"]):
        raise ValueError("wrong SSP1 row width")
    data = bytes.fromhex(result["header_hex"] + "".join(result["rows_hex"]))
    checked = decode(data, hz, 500, 3, simulated=simulated, partition=True)
    if not all(result.get(k) == v and k in result for k, v in checked.items()):
        raise ValueError("archive summary and raw SSP1 record differ")
    return checked
