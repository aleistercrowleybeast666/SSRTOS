"""Regenerate just the public measurement block of the offline review page."""
import argparse
import json
from pathlib import Path
import re
import sys

import control_loop_report as loops
import footprint_report

ROOT = Path(__file__).resolve().parents[2]
HARDWARE = ROOT/"tests/hardware"
sys.path.insert(0, str(HARDWARE))
import control_loop
import job_trace
import latency
import service_load
import service_probe

DOC = ROOT/"docs/REVIEW.html"
BEGIN = '<script type="application/json" id="measurements">'
END = '</script>'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def load(path):
    return json.loads(path.read_bytes())


def observed(board, case):
    row = load(HARDWARE/"results"/f"{board}-{case}.json")
    before, data = row["program"], row["observation"]
    require(row["hardware"] and data["result"] == "PASS" and data["matched_elf"]
            and data["model"] == before["model"] == loops.MODELS[board]
            and before["verified"] and before["elf"] == data["elf"]
            and data["cfsr"] == 0, f"incomplete measurement {board}-{case}")
    return data


def timing(board):
    old, new = [loops.read(board, tag)[1] for tag in ("baseline", "cycles")]
    traces = []
    for data in (old, new):
        frames = []
        for i in range(0, 64, 2):
            a, b = [job_trace.ROW.unpack(bytes.fromhex(item)) for item in data["rows_hex"][i:i+2]]
            frames.append([(a[5]-a[3]) % (1 << 32), (b[5]-b[3]) % (1 << 32),
                           (b[5]-a[3]) % (1 << 32)])
        require([max(row) for row in zip(*frames)] ==
                [group["elapsed_cycles"]["maximum"] for group in data["grouped"]]
                + [data["sample_to_completion"]["maximum"]], "inconsistent frame maxima")
        traces.append(frames)
    irq = latency.replay(observed(board, "latency-cycles"))
    timed = service_load.replay(observed(board, "service_load-cycles"), 16_000_000)
    require(irq["count"] == 256 and timed["response"]["releases"] == 256
            and timed["deadline_events"] == 0 and timed["exhaustion_events"] == 0,
            "incomplete latency or load record")
    later = loops.read(board, "progress")[1]
    seconds, rounds = control_loop.progress(new, later)
    return dict(frames=traces, progress=dict(seconds=seconds, rounds=rounds),
                notify=irq["metrics"]["notify"]["max"],
                wake=irq["metrics"]["wake"]["max"],
                checking=timed["response"]["while_checking"]["maximum"],
                checked=timed["response"]["while_checking"]["count"])


def services(board):
    records = {}
    for case in ("services", "telemetry", "firmware_check"):
        records[case] = service_probe.replay(observed(board, case))
    return dict(checks=records["services"]["services"], bus=records["services"]["delta"],
                files=records["telemetry"]["delta"], update=records["firmware_check"]["candidate"])


def payload():
    require(footprint_report.compare() == footprint_report.OUT.read_text(encoding="utf-8"), "stale footprint")
    require(loops.render() == loops.DOC.read_text(encoding="utf-8"), "stale control loop report")
    sizes = load(footprint_report.DIR/"size.json")
    old = load(footprint_report.DIR/"size-before.json")
    require(len(sizes) == 39 and old["kernel_revision"] == "4951195", "unexpected cost matrix")
    costs = {}
    for name, row in sizes.items():
        require(re.fullmatch(r"[A-Za-z0-9]+", name) and row["flash"] > 0
                and row["ram"] >= row["idle"] + row["msp"] + row["thread_stacks"]
                and (row["base"] is None or row["base"] in sizes), "bad resource row")
        costs[name] = {k: row[k] for k in ("flash", "elf_load", "bin", "ram", "msp", "thread_stacks", "base")}
        costs[name]["runtime"] = row["layout"]["runtime"]
    previous = {key: {k: old["results"][key][k] for k in ("flash", "ram")}
                for key in ("Minimal407", "Minimal103")}
    boards = {key: dict(model=model, **timing(key), **services(key)) for key, model in loops.MODELS.items()}
    return dict(costs=costs, previous=previous, boards=boards)


def render():
    text = DOC.read_text(encoding="utf-8")
    require(text.count(BEGIN) == 1, "missing measurement block")
    before, remainder = text.split(BEGIN)
    _, after = remainder.split(END, 1)
    data = json.dumps(payload(), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    require("<" not in data and ">" not in data and "&" not in data, "unexpected data character")
    return before + BEGIN + "\n" + data + "\n" + END + after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    output = render()
    if options.check:
        require(output == DOC.read_text(encoding="utf-8"), "review page measurements are stale")
    else:
        DOC.write_text(output, encoding="utf-8", newline="\n")
    print("PASS review page, 39 sizes, 128 control periods and 2 boards of service and latency records")


if __name__ == "__main__":
    main()
