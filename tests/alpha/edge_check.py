"""Independent validation of TIMER IRQ, dispatch phase, mask samples and charged CPU."""
from collections import Counter
import json
from copy import deepcopy
from pathlib import Path
import argparse
import alpha_support as c
from alpha_support import require
import diagnostic
import edges
import mix
import night

MASK = (1 << 32) - 1
FIELDS = ("svc", "systick", "pendsv", "tim5", "fault", "peripheral", "boot")
RESULTS = c.RECORDS / "edges.json"


def collect(path):
    data = {}
    for board in c.BOARDS:
        root = path / ("diag_" + board)
        row = c.read(root / "checked.json")
        head = row["state"].pop("edge")
        require(len(head) * 4 == edges.SIZE and head[5] == 512 and head[4] <= 64, "bad length")
        # Export only written records. Never include untouched SRAM or probe identifiers.
        row["header"] = head[:22]
        row["irq"] = [head[i:i+4] for i in range(32, 32+4*head[4], 4)]
        row["intervals"] = [head[i:i+7] for i in range(288, len(head), 7)]
        events = [json.loads(line) for line in (root / "attempts.jsonl").read_text().splitlines()]
        require(events[-1]["sample"]["edge"] == head, "last sample missing")
        row["rejected"] = [dict(utc=e["sample"]["utc"], job=e["sample"]["job"]) for e in events[:-1]]
        data[board] = row
    return data


def stats(values, rate):
    items = sorted(values)
    n = len(items)
    require(n > 0 and rate > 0, "empty timing set")
    counts = dict(minimum=items[0], mean=round(sum(items)/n, 6), p99=items[(99*n-1)//100],
                  p999=items[(999*n-1)//1000], maximum=items[-1])
    return dict(n=n, counter_hz=rate, counts=counts, us={k: round(v*1e6/rate, 6) for k, v in counts.items()})


def check(board, row, *, binding=True):
    clock = mix.profile(board)
    hz, unit = clock.counter, clock.counter//500
    if binding:
        diagnostic.check_binding(board, row["binding"], row["program"], edges=True, archived=True)
    state = row["state"]
    job = night.validate_stop(board, state)
    require(not state["commanded_reset"] and
            c.replay.utc(row["program"]["observed_utc"]) <= c.replay.utc(state["utc"])
            and all(x["job"][1] == x["job"][-1] == x["job"][2] == 0 and
                    c.replay.utc(x["utc"]) < c.replay.utc(state["utc"]) for x in row["rejected"]),
            "unexpected reset, rejection or chronology")
    h, irq, data = row["header"], row["irq"], row["intervals"]
    require(len(h) == 22 and h[0] == 0x53534531 and 0 < h[1] < unit and h[3] < 7
            and 0 < h[4] == len(irq) <= 64 and h[4] == min(h[14], 64)
            and h[5] == len(data) == 512 and h[6:8] == [0, 0], "incomplete edge ledger")
    require(all(len(a) == 4 for a in irq) and all(len(a) == 7 for a in data) and
            all(type(x) == int and 0 <= x <= MASK for packet in [h, *irq, *data] for x in packet),
            "bad 32-bit telemetry")
    masks = {label: dict(calls=n, peak=peak, us=round(peak*1e6/hz, 6))
             for label, n, peak in zip(FIELDS, h[8::2], h[9::2], strict=True)}
    require(masks["boot"]["calls"] == 1 and masks["peripheral"]["calls"] == 0 and
            masks["fault"]["calls"] >= job["faults"]
            and all(((info["calls"] == info["peak"] == 0) if label == "peripheral"
                     else info["calls"] > 0 and 0 < info["peak"] < unit)
                    for label, info in masks.items()), "invalid mask counts")
    compare = {}
    for stamp, match, flags, enable in irq:
        lag = (stamp - match) & MASK
        require(lag < unit and enable == 2 and flags & 2 and match not in compare,
                "missing compare evidence or stale register")
        compare[match] = lag
    first = {}
    totals = Counter()
    events = Counter()
    debits = []
    previous = prev_t = 0
    origin = h[1]
    for i, (tick, thread, start, end, grant, reason, stopped) in enumerate(data):
        duration = (end-start) & MASK
        frame, phase = divmod(tick, 40)
        group = frame, thread
        require(prev_t <= tick and thread == int(phase >= 20)
                and reason in (1, 2, 3, 4) and stopped in (0, 1)
                and 0 < duration < unit*2 and ((start-previous) & MASK) < unit*40
                and grant == 13*unit - totals[group] and grant > 0
                and stopped == int(duration >= grant), "incorrect charge, event order or owner")
        if i:
            require(0 <= ((start-origin) & MASK) - tick*unit < unit, "unexpected dispatch phase")
        prev_t, previous = tick, end
        first.setdefault(group, start)
        totals[group] += duration
        if reason == 3:
            key = (start + grant) & MASK
            require(key in compare and stopped == 1 and compare[key] <= duration-grant,
                    "IRQ not paired with matching debit")
        if reason == 4:
            require(thread == 0 and frame % 4 == 1 and not stopped, "unplanned fault")
            events[frame] += 1
        if stopped:
            require(thread == 0 and frame % 4 == 3, "unplanned exhaustion")
            events[frame] += 1
            debits.append(duration-grant)
    complete = data[-1][0]//40
    require(complete >= 16 and all(events[f] == (f % 2) for f in range(complete)), "wrong event sequence")
    offsets = [[], []]
    overload = []
    for f in range(1, complete):
        for tid in (0, 1):
            require((f, tid) in first, "missing first dispatch")
            latency = ((first[f, tid]-origin) & MASK) - (f*40+tid*20)*unit
            require(0 <= latency < unit, "first dispatch outside first tick")
            offsets[tid].append(latency)
        if f % 4 == 3:
            require(totals[f, 0] >= 13 * unit, "incomplete overload accounting")
            overload.append(totals[f, 0])
    return dict(elf=row["program"]["elf"], cpu=clock.cpu, frequency=hz,
                irq=stats(compare.values(), hz), debit=stats(debits, hz), mask=masks,
                first_dispatch=[stats(q, hz) for q in offsets], complete=complete,
                overload=stats(overload, hz), hardware_bound=None, minimum_service=None)


def negative(board, row):
    count = 0
    for name, index, field, value in (
            ("header", 0, None, 0), ("header", 4, None, 0), ("header", 5, None, 511),
            ("header", 9, None, 0), ("header", 15, None, 0), ("header", 1, None, 0),
            ("irq", 0, 0, 0), ("irq", 0, 1, 0), ("irq", 0, 2, 0), ("irq", 0, 3, 0),
            ("intervals", 0, 0, 10), ("intervals", 0, 1, 1), ("intervals", 0, 2, 1 << 32),
            ("intervals", 0, 3, 0), ("intervals", 0, 4, 1), ("intervals", 0, 5, 4),
            ("intervals", 0, 6, 1)):
        sample = deepcopy(row)
        if field is None:
            sample[name][index] = value
        else:
            sample[name][index][field] = value
        try:
            check(board, sample, binding=False)
        except ValueError:
            count += 1
            continue
        raise AssertionError("accepted change " + str((name, index, field, value)))
    return count


def validate(data, controls=False):
    require(set(data) == set(c.BOARDS), "incomplete edge boards")
    output = {}
    for b, row in data.items():
        report = check(b, row)
        output[b] = report
        print(b, "complete frames", report["complete"], "observed maxima (us)", "compare to sample",
              report["irq"]["us"]["maximum"], "stop debit", report["debit"]["us"]["maximum"])
        if controls:
            print("PASS", negative(b, row), "controls")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path, help="already captured private diagnostic folders")
    parser.add_argument("--negative", action="store_true")
    args = parser.parse_args()
    data = collect(args.collect) if args.collect else c.read(RESULTS)
    validate(data, args.negative)
    if args.collect:
        c.write_new(RESULTS, data)
