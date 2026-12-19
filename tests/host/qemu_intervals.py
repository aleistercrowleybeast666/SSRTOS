"""Replay nested dispatches, then audit a saved QEMU trace summary without a target."""
from bisect import bisect_left
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "performance"))
from qemu_bench import DESCRIPTION, FIXED, Intervals, SAMPLES


def replay(events):
    markers = [f"Bench_{name}{side}" for name in (*FIXED, "Restart", "Sleep") for side in ("Begin", "End")]
    markers += ["SysTick_Handler", "ss_arch_tick", "ss_arch_idle", "Bench_Accept",
                "ss_arch_test_finish", "ss_arch_fault", "PendSV_Handler", "MpuBegin", "MpuEnd"]
    loc = {name: 0x8000000 + i * 16 for i, name in enumerate(markers)}
    trace = Intervals(loc, [{"flash": 0x8010000, "flash_bytes": 0x2000}])
    keys = dict(zip("WEPBXTt", ("Bench_WakeBegin", "Bench_WakeEnd", "PendSV_Handler",
                                "MpuBegin", "MpuEnd", "SysTick_Handler", "ss_arch_tick"), strict=True))
    previous = 0
    for marker, n in events:
        pc = loc[keys[marker]]
        trace.observe(pc, previous, n)
        previous = pc
    return trace


def synthetic():
    trace = replay(zip("WPBXTtPBXE", (1, 5, 10, 20, 21, 23, 30, 32, 38, 50), strict=True))
    assert [trace.results[name] for name in ("Wake", "Switch", "Mpu")] == [[49], [20], [6]]
    assert [trace.interruptions[name] for name in ("Wake", "Switch", "Mpu")] == [1, 0, 0]
    assert trace.wake_segments == [{"start": 1, "end": 50, "segments": [
        dict(pendsv=5, tick=0, mpu_begin=10, mpu_begin_tick=0, mpu_end=20, mpu_end_tick=0),
        dict(pendsv=30, tick=1, mpu_begin=32, mpu_begin_tick=1, mpu_end=38, mpu_end_tick=1)]}]
    for events, spans, interruptions in (("WPBXE", 1, [0, 0, 0]), ("WPBTtXE", 1, [1, 1, 1]),
                                         ("WPBXTtPBXTtPBXE", 3, [1, 0, 0])):
        trial = replay(zip(events, range(1, len(events) + 1), strict=True))
        assert len(trial.wake_segments[0]["segments"]) == spans and not trial.pending and not trial.begin
        assert [trial.interruptions[key] for key in ("Wake", "Switch", "Mpu")] == interruptions
    bad = ("WE", "WPE", "WPBE", "WPBBXE", "WPXXE", "WPBXBXE", "WPBXPBXE", "WPBTtPBXE",
           "WPBXTtPE", "WWPBXE", "WPBXTTPBXE", "WPBXXE", "WPBXTtPBETtX")
    for events in bad:
        try:
            replay(zip(events, range(1, len(events) + 1), strict=True))
        except RuntimeError:
            continue
        raise AssertionError(events)
    print(f"PASS 4 positive and {len(bad)} invalid dispatch traces")


def audit_run(run):
    history, ticks = run["wake_segments"], run["systick_records"]
    assert ticks == sorted(set(ticks)) and 0 < ticks[0] < ticks[-1] < run["records"]
    assert len(ticks) == len(run["raw"]["TickPrologue"])
    assert len(history) == SAMPLES and set(run["raw"]) == set(DESCRIPTION)
    assert all(len(run["raw"][key]) == SAMPLES for key in DESCRIPTION if key not in ("TickPrologue", "BudgetStop"))
    assert len(run["raw"]["BudgetStop"]) >= SAMPLES
    interrupted = dict.fromkeys(("Wake", "Switch", "Mpu"), 0)
    end = dispatches = 0
    for i, wake in enumerate(history):
        start = wake["start"]
        assert end < start < wake["end"] < run["records"] and wake["segments"]
        assert start not in ticks and wake["end"] not in ticks
        prior = start
        prior_tick = -1
        for segment in wake["segments"]:
            p, b, e = (segment[key] for key in ("pendsv", "mpu_begin", "mpu_end"))
            assert prior < p < b < e < wake["end"]
            assert prior_tick < segment["tick"]
            for key, index in (("tick", p), ("mpu_begin_tick", b), ("mpu_end_tick", e)):
                assert index not in ticks and segment[key] == bisect_left(ticks, index)
            prior, prior_tick = e, segment["tick"]
            dispatches += 1
        end = wake["end"]
        for name, left, right in (("Wake", start, end), ("Switch", p, end), ("Mpu", b, e)):
            assert run["raw"][name][i] == right - left
            interrupted[name] += int(bisect_left(ticks, left) < bisect_left(ticks, right))
    assert all(run["with_systick"][k] == v for k, v in interrupted.items())
    return dispatches


def check_report(report):
    assert report["hardware"] is None and report["wcet"] is None and report["proven_stop_bound"] is None
    runs = report["runs"]
    assert runs and set(report["summary"]) == set(DESCRIPTION)
    count = sum(audit_run(run) for run in runs)
    for name, stat in report["summary"].items():
        values = sorted(x for run in runs for x in run["raw"][name])
        n = len(values)
        assert values[0] > 0 and stat == dict(count=n, min=values[0], max=values[-1],
                                              median=(values[(n - 1) // 2] + values[n // 2]) / 2,
                                              p95=values[(95 * n - 1) // 100])
    same = all(r["raw"] == runs[0]["raw"] for r in runs) if len(runs) > 1 else None
    assert report["identical_samples"] is same
    return count


def audit(path):
    report = json.loads(path.read_bytes())
    n = check_report(report)
    for damage in range(7):
        copy = deepcopy(report)
        one = copy["runs"][0]
        wake = one["wake_segments"][0]
        if damage == 0:
            wake["segments"].clear()
        elif damage == 1:
            wake["segments"][0]["mpu_end_tick"] += 1
        elif damage == 2:
            wake["segments"][0]["pendsv"] = wake["start"]
        elif damage == 3:
            one["raw"]["Mpu"][0] += 1
        elif damage == 4:
            one["with_systick"]["Switch"] += 1
        elif damage == 5:
            del one["systick_records"][-1]
        else:
            copy["summary"]["Wake"]["p95"] += 1
        try:
            check_report(copy)
        except AssertionError:
            continue
        raise AssertionError(damage)
    print(f"PASS {SAMPLES * len(report['runs'])} wakes, {n} PendSVs, {len(DESCRIPTION)} summaries and 7 negative controls")


if __name__ == "__main__":
    synthetic()
    for saved in sys.argv[1:]:
        audit(Path(saved))
