"""Synthetic SSBT1 boundary checks. This module never operates a board."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hardware"))
import accept
import guard
import interval_trace as it
import prepare


def synthetic(case, model, *, fault_tick=None):
    # Intentionally straddle the 32-bit counter boundary in the first row.
    unit = it.UNITS[model]
    config = it.reference(case, model)
    frame = config["kernel"]["frame_ticks"]
    header = [it.MAGIC, 1, it.COUNT, unit, it.COUNT, 0, 300, 0, 0, 0, 1, 10, 1, 20, 1, 50,
              0, 0, 0, 0, 0, 0, it.MAGIC ^ it.MASK, it.COUNT]
    if case == "bench_io_trace":
        header[20:22] = [300, 65]
    rows = []
    totals = [0] * len(config["apps"])
    epoch = 0
    while len(rows) < it.COUNT:
        tid = 0
        for app, desc in enumerate(config["apps"]):
            if case == "bench_lock_trace" and epoch == 2 and app == 0:
                tid += len(desc["threads"])
                continue
            occupied = 0
            for j, thread in enumerate(desc["threads"]):
                if len(rows) == it.COUNT:
                    break
                tick = epoch * frame + config["windows"][app]["start_ticks"] + j
                if case == "bench_lock_trace" and tid == 2 and epoch == 1 and fault_tick is not None:
                    # An explicit witness is required when pairing a synthetic
                    # trace with an independently observed supervisor record.
                    assert tick <= fault_tick < epoch * frame + config["windows"][1]["start_ticks"]
                    tick = fault_tick
                start = tick * unit - 32
                dt = unit // 2
                occupied += dt
                totals[app] += dt
                cause = 2 if j == 0 else 1
                if case == "bench_lock_trace" and tid == 2 and epoch == 1:
                    cause = 4
                    header[18] += 1
                    header[19] = 110
                flags = tid + (app << 8) + (cause << 16)
                rows.append([tick, flags, start & it.MASK, (start + dt) & it.MASK,
                             thread["budget_ticks"] * unit, dt, occupied % unit, totals[app]])
                tid += 1
        epoch += 1
    header[7] = rows[-1][3]
    return header, rows


def reject(fn):
    try:
        fn()
    except ValueError:
        return 1
    raise AssertionError("invalid trace accepted")


def check(case, model):
    h, rows = synthetic(case, model)
    result = it.analyze(h, rows, case, model)
    assert result["numerical_wcet"] is result["proven_stop_bound"] is None
    assert result["first_dispatch_period_error"]["maximum"] == 0
    if case == "bench_lock_trace":
        assert result["fault_to_worker"]["count"] == 1
        assert result["fault_to_peer"]["maximum"] < result["fault_to_worker"]["minimum"]
    else:
        assert result["fault_to_peer"] is None and not result["faults"]
    controls = 0
    if case == "bench_lock_trace":
        for i, kind in ((2, 4), (7, 1), (14, 4)):
            bad = deepcopy(rows)
            bad[i][1] = (bad[i][1] & 65535) | (kind << 16)
            controls += reject(lambda: it.analyze(h, bad, case, model))
        bad = deepcopy(rows)
        bad[12][0] = 2 * 64 + 1
        controls += reject(lambda: it.analyze(h, bad, case, model))
    for i in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11, 18, 22, 23):
        bad = h.copy()
        bad[i] = {11: 0, 18: h[i] + 8}.get(i, h[i] ^ 1)
        controls += reject(lambda: it.analyze(bad, rows, case, model))
    for i, change in enumerate([55, 255, 1, 1, 1, 1, 1, 1]):
        bad = deepcopy(rows)
        bad[2][i] ^= change
        controls += reject(lambda: it.analyze(h, bad, case, model))
    controls += reject(lambda: it.analyze(h, rows[:-1], case, model))
    controls += reject(lambda: it.analyze(h, rows[1:] + rows[:1], case, model))
    return controls


def main():
    count = 0
    with tempfile.TemporaryDirectory() as temp:
        for board in accept.BOARDS:
            for k in prepare.TRACE:
                path = prepare.prepare(board, k, Path(temp))
                hw, cfg = [tomllib.loads((path / (n + ".toml")).read_text(encoding="ascii"))
                           for n in ("hardware", "system")]
                assert cfg == it.reference("bench_" + k, hw["mcu"])
                guard.validate_plan(hw, cfg)
                assert accept.fixture(board, k, Path(temp)) == path
                count += check(cfg["name"], hw["mcu"])
                cfg["kernel"]["budget_trace"] = False
                count += reject(lambda: guard.validate_plan(hw, cfg))
    print("PASS nine synthetic SSBT1 fixtures and", count, "negative controls")


if __name__ == "__main__":
    main()
