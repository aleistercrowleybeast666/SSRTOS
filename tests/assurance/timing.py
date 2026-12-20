"""Replay disjoint time intervals without inheriting bounds across binaries."""
import argparse
import json
import sys
from copy import deepcopy
from common import ROOT, fingerprints, require, save, sha

PERF = ROOT / "tests/performance"
LAB = ROOT / "tests/hardware/results"
sys.path.insert(0, str(PERF))
import hardware_report
import jobs_hardware
import latency_report
import schedule_trace


def model_bounds(report, model, hz):
    latency = report["latency"]
    require(report["implementation_proven"] is False and report["hardware_time_proven"] is False
            and report["verified_protected"] is False and latency["hardware_time_proven"] is False
            and report["mcu"] == latency["target"]["mcu"] == model
            and report["status"] == report["deadline_status"] == latency["status"] == "conditional"
            and report["deadline_certificates"] == report["minimum_certificates"] == 2, "scope")
    for key, name in (("model", "SSRealtime"), ("clock_model", "SSClock")):
        require(report["inputs"][key] == sha((ROOT / f"proof/{name}.lean").read_bytes()),
                "model version changed")
    costs = latency["declared"]
    total = sum(v for k, v in costs.items() if k.endswith("_cycles"))
    period = hz // 500
    require(latency["tick_hz"] == 500 and latency["nominal_cpu_hz"] == hz
            and latency["cycles_per_tick"] == period and latency["sampling_cycles"] == period - 1
            and 0 < total == latency["edge_response_cycles"] < period, "edge accounting")
    minimum = costs["min_cpu_hz"]
    require(0 < minimum <= hz and all(type(v) is int and v >= 0 for v in costs.values()),
            "invalid cost assumption")
    cycles = period - 1 + total
    ns = (cycles * 1_000_000_000 + minimum - 1) // minimum
    require(latency["stop_cycles"] == cycles and ns == latency["stop_ns"] <= costs["stop_limit_ns"]
            and str(ns) == latency["stop_ns_decimal"], "stop conversion")
    supply = {}
    for row, name, deadline, gross, demand in zip(report["timing"]["rows"],
            ("Sample_Run", "Adjust_Run"), (30, 32), (12, 14), (4, 10), strict=True):
        require(row["entry"] == name and row["period_ticks"] == 40 and row["deadline_ticks"] == deadline
                and row["gross_supply_ticks"] == gross and row["known_demand_ticks"] == demand
                and row["reserve_ticks"] == 4 and not row["missing_or_unsupported"]
                and row["net_supply_if_stated_bounds_hold"] == gross - 4 >= demand,
                "supply/overhead mismatch")
        supply[name] = dict(deadline=deadline, gross=gross, net=gross - 4, demand=demand,
                            margin=gross - 4 - demand)
    return dict(scope=report["timing"]["basis"], assumptions=costs, supply_ticks=supply,
                edge_cycles=total, sampled_stop_cycles=cycles, conditional_stop_ns=ns)


def controls(report, model, hz):
    for keys, value in [(("verified_protected",), True), (("hardware_time_proven",), True),
                        (("latency", "stop_ns"), 0), (("latency", "declared", "masked_cycles"), 0),
                        (("timing", "rows", 1, "reserve_ticks"), 3),
                        (("timing", "rows", 1, "known_demand_ticks"), 11)]:
        changed = deepcopy(report)
        field = changed
        for k in keys[:-1]:
            field = field[k]
        field[keys[-1]] = value
        try:
            model_bounds(changed, model, hz)
        except ValueError:
            continue
        raise AssertionError(keys)


def summarize(board, model, mhz, sources):
    hz = mhz * 1_000_000
    records, images = {}, {}
    for name in ("benchmark", "partition", "jobs", "latency"):
        if name == "latency" and board not in latency_report.BOARDS:
            continue
        path = LAB / f"{board}-{name}-cycles.json"
        sources.append(path)
        data = json.loads(path.read_bytes())
        records[name] = data
        f, o = data["program"], data["observation"]
        require(data["hardware"] and f["verified"] and o["matched_elf"] and f["elf"] == o["elf"]
                and f["model"] == o["model"] == model and o["result"] == "PASS"
                and f.get("status", "STANDARD" if name == "benchmark" else None) == "STANDARD",
                "unexpected physical source")
        images[name] = o["elf"]
    require(len(set(images.values())) == len(images), "different profiles mixed")
    bench = hardware_report.validated(board, model, mhz)
    require(bench["physical_stop_bound"] is None and bench["external_irq_latency"] is None
            and bench["clock_hz_measured"] is None and bench["wcet"] is None, "scope changed")
    summary = {key: v["max"] for key, v in bench["metrics"].items()}
    part = schedule_trace.replay(records["partition"]["observation"], hz, simulated=False)
    require(part["proves_wcet"] is False and part["count"] == 1024 and part["complete"],
            "partition scope changed")
    active = part["active_tick_intervals"]
    dispatch = {k: part[k] for k in ("entry_to_dispatch", "limit_entry_to_dispatch", "active_tick_intervals")}
    dispatch["active_interval_minus_nominal_cycles"] = [
        active[k] - part["cycles_per_tick"] for k in ("minimum", "maximum")]
    jobs = json.loads((PERF / "results/job-paths.json").read_bytes())["captures"][board]
    groups = jobs_hardware.verified(board, jobs, records["jobs"])
    ipc = None
    if "latency" in images:
        ipc = latency_report.read(board, "cycles")["metrics"]["notify"]["max"]
    certificate = PERF / f"results/realtime-{board}.json"
    sources.append(certificate)
    report = json.loads(certificate.read_bytes())
    controls(report, model, hz)
    measured = dict(historical_standard_elf=images, nominal_hz=hz, benchmark_max_cycles_32=summary,
                    partition=dispatch, jobs_max_cycles_32_each=[g["elapsed_cycles"]["maximum"] for g in groups],
                    no_mpu_notify_to_resumed_max_cycles_256=ipc)
    return {"measured": measured, "conditional_example": model_bounds(report, model, hz)}


def main(check):
    sources = [__file__, PERF / "results/job-paths.json", PERF / "jobs_hardware.py",
               PERF / "hardware_report.py", PERF / "latency_report.py", PERF / "job_report.py",
               "proof/SSRealtime.lean", "proof/SSClock.lean"]
    sources += [LAB.parent / f"{name}.py" for name in ("samples", "job_trace", "latency", "schedule_trace")]
    boards = {b:summarize(b, *spec, sources) for b, spec in hardware_report.BOARDS.items()}
    unknown = ["switch_wcet", "external_irq_response", "maximum_nonpreemptible",
               "ipc_end_to_end", "physical_budget_stop", "physical_partition_phase_error",
               "fault_to_first_safe_output", "workload_independent_cpu_supply"]
    save("timing.json", {"sources": fingerprints(sources), "boards": boards,
                         "unconditional_hardware_bounds": dict.fromkeys(unknown),
                         "automatic_credit": False, "applies_to_protected_dev": False}, check)
    print("PASS 11 historical images, 3 conditional examples, 18 negative controls, 8 unknown bounds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)
