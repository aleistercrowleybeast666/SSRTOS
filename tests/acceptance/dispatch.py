"""Recompute the control release property independently of the workload split.

This is an orthogonal check. A failed physical service_load capture keeps its
FAIL result even if all control releases were observed at their expected tick.
"""
from hashlib import sha256
import json
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "hardware"))
import schedule_trace as trace
import service_load


def require(condition, description):
    if not condition:
        raise ValueError(description)


def dispatch(raw, updater, control, hz):
    capture = trace.decode(raw, hz, 1000, 2)
    require(capture["complete"] and capture["counter_status"] == 1, "requires complete physical SSP1")
    evidence = service_load.validate_reports(updater, control)
    finish = evidence["check_ticks"] + 1
    rows = [trace.ROW.unpack(bytes.fromhex(line)) for line in capture["rows_hex"]]
    releases = []
    conflicts = []
    for i, row in enumerate(rows, 1):
        tick, interrupted, billed, selected, flags, due, jobs, entry, chosen, _ = row
        require(tick == i and not flags and not due and billed == interrupted, f"bad tick {i}")
        # A completed control job must already have yielded on exit from
        # each one-tick window. Only the updater or idle may be interrupted.
        require(interrupted in (0, trace.IDLE) and (i % 4 != 1 or interrupted == trace.IDLE),
                f"control overrun at {i}")
        if i % 4:
            require(not jobs and selected in (0, trace.IDLE), f"early release at {i}")
            continue
        require(jobs == 2 and selected == 1, f"missing control dispatch at {i}")
        cycles = (chosen - entry) & 0xffffffff
        # A coarse sanity check, not a measurement to the first instruction.
        require(0 < cycles < hz // 1000, f"dispatch span at {i}")
        releases.append(cycles)
        if (tick <= finish) != (interrupted == 0):
            conflicts.append(dict(tick=tick, interrupted=interrupted, selected=selected,
                                  previous_selection=rows[i-2][3],
                                  next_interrupted=rows[i][1] if i < len(rows) else None,
                                  dispatch_counts=cycles))
    require(len(releases) == 256, "missing releases")
    require(evidence["completed"] > len(releases) and evidence["missed"] == 0, "controller not live")
    return dict(releases=len(releases), dispatch_counts=trace.statistics(releases),
                workload_split_conflicts=conflicts, finish_tick=finish,
                missed=evidence["missed"], completed=evidence["completed"])


def replay(label, name, record):
    board = name.split("-")[0]
    hz = {"f407ve": 16_000_000, "g474rc": 16_000_000, "h743zi": 64_000_000}[board]
    observation = record["observation"]
    if "raw_hex" in observation:
        require(observation["result"] == "FAIL", "failure upgraded")
        raw = bytes.fromhex(observation["raw_hex"])
        require(sha256(raw).hexdigest() == observation["raw_sha256"], "raw digest")
    else:
        service_load.replay(observation, hz)
        raw = bytes.fromhex(observation["header_hex"] + "".join(observation["rows_hex"]))
    result = dispatch(raw, bytes.fromhex(observation["updater_hex"]),
                      bytes.fromhex(observation["control_hex"]), hz)
    require(bool(result["workload_split_conflicts"]) == (observation["result"] == "FAIL"),
            "inconsistent workload classification")
    return dict(stage=label, board=board, control_release="PASS",
                service_load=observation["result"], **result)


def main():
    results = []
    for path in sorted((BASE / "checkpoints").glob("*.json")):
        records = json.loads(path.read_bytes()).get("runs", {})
        for key, record in records.items():
            if key.endswith("-service_load"):
                results.append(replay(path.stem, key, record))
    require(len(results) >= 6, "missing service_load traces")
    print(json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
