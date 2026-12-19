"""Test the public timing contract down to one cycle and one nanosecond."""
import json
from pathlib import Path
import sys
import tempfile
import tomllib

from editor import run, ROOT

sys.path.insert(0, str(ROOT / "tests/hardware"))
from prepare import prepare


def ceil_ns(cycles, hz):
    ns, remainder = divmod(cycles * 1_000_000_000, hz)
    return ns + bool(remainder)


def crosscheck(project, report):
    hw = tomllib.loads((project / "hardware.toml").read_text(encoding="utf-8"))
    spec = tomllib.loads((project / "system.toml").read_text(encoding="utf-8"))
    kernel = spec["kernel"]
    cost = kernel["latency"]
    p, rem = divmod(hw["cpu_hz"], kernel["tick_hz"])
    lag = sum(v for k, v in cost.items() if k.endswith("_cycles"))
    stop = p - 1 + lag
    frequency = cost["min_cpu_hz"]
    latency = report["latency"]
    assert not rem and 2 <= p <= 2**24 and 0 < frequency <= hw["cpu_hz"]
    assert latency["declared"] == cost
    assert latency["status"] == "conditional" and latency["timer"] == "sysTick"
    assert not latency["hardware_time_proven"] and not report["implementation_proven"]
    assert not report["verified_protected"] and not report["hardware_time_proven"]
    assert latency["target"]["mcu"] == hw["mcu"] == report["mcu"]
    assert latency["target"]["cpu"] == report["cpu"]
    assert latency["target"]["icache"] == hw.get("icache", False)
    assert latency["target"]["dcache"] == hw.get("dcache", False)
    assert latency["target"]["mpu"] == kernel["mpu"]
    assert latency["strictly_before_next_edge"] and latency["within_stop_limit"]
    assert latency["cycles_per_tick"] == latency["timer_counts_per_tick"] == p
    assert latency["systick_reload"] == latency["sampling_cycles"] == p - 1
    assert latency["edge_response_cycles"] == lag < p and latency["stop_cycles"] == stop
    assert int(latency["stop_ns_decimal"]) == latency["stop_ns"] == ceil_ns(stop, frequency)
    assert latency["stop_ns"] <= cost["stop_limit_ns"]
    assert "SS.cfgLatency0" in report["transitive_axioms"]
    budgets = {item["budget_ticks"] for a in spec["apps"] for item in (a, *a["threads"])}
    assert [e["budget_ticks"] for e in latency["epoch_bounds"]] == sorted(budgets)
    for epoch in latency["epoch_bounds"]:
        budget = epoch["budget_ticks"]
        count = cost["max_intervals_per_budget"]
        assert epoch["max_intervals"] == count
        assert f"SS.cfgEpoch0_{budget}" in report["transitive_axioms"]
        cycles = budget * p + count * stop
        assert int(epoch["cycles_decimal"]) == cycles
        assert int(epoch["ns_decimal"]) == ceil_ns(cycles, frequency)


def exercise(base):
    project = prepare("f407ve", "realtime", base)
    sysfile = project / "system.toml"
    src = sysfile.read_text(encoding="utf-8")
    bounds = tomllib.loads(src)["kernel"]["latency"]

    def write(**args):
        s = src
        for key, value in args.items():
            old = f"\n{key} = {bounds[key]}\n"
            assert s.count(old) == 1
            s = s.replace(old, f"\n{key} = {value}\n")
        sysfile.write_text(s, encoding="utf-8", newline="\n")

    for key, value in [("min_cpu_hz", 0), ("min_cpu_hz", 16000001), ("stop_limit_ns", 0),
                       ("max_intervals_per_budget", 0), ("fpu_cycles", 0), ("mpu_cycles", 0),
                       ("memory_cycles", 0), ("exception_cycles", 0), ("tick_body_cycles", 0),
                       ("masked_cycles", 0), ("dispatch_cycles", 0)]:
        write(**{key: value})
        run("validate", project, error="SS333")
    print("PASS explicit limits, frequency and cost of active paths", flush=True)

    write(stop_limit_ns=3673267)
    good = run("realtime", project, "--require-latency", "--strict")
    crosscheck(project, good)
    assert good == run("realtime", project, "--require-latency", "--strict", "--check")

    write(stop_limit_ns=3673266)
    run("realtime", project, "--require-latency", error="SS427")
    report = json.loads((project / ".ss/realtime/report.json").read_bytes())
    assert report["deadline_status"] == "conditional" and report["status"] == "insufficient"
    assert not report["latency"]["within_stop_limit"] and report["latency"]["strictly_before_next_edge"]
    assert not report["latency"]["epoch_bounds"]
    assert "SS.cfgLatencyRefused0" in report["transitive_axioms"]
    assert "SS.cfgLatency0" not in report["transitive_axioms"]
    run("realtime", project, "--strict", "--check", error="SS427")
    print("PASS exact bound accepted and one nanosecond short refused", flush=True)

    write(stop_limit_ns=8000000, masked_cycles=10900)
    bad = run("realtime", project)
    assert bad["status"] == "insufficient" and bad["latency"]["within_stop_limit"]
    assert bad["latency"]["edge_response_cycles"] == 32000
    assert not bad["latency"]["strictly_before_next_edge"]
    assert "SS.cfgLatencyRefused0" in bad["transitive_axioms"]
    write(stop_limit_ns=8000000, masked_cycles=10899)
    crosscheck(project, run("realtime", project, "--strict", "--require-latency"))
    print("PASS latency one cycle below next edge accepted, equality refused", flush=True)

    sysfile.write_text(src.replace(", wcet_ticks = 3", ""), encoding="utf-8")
    no_wc = run("realtime", project, "--require-latency")
    assert no_wc["status"] == "unknown" and not no_wc["deadline_certificates"]
    crosscheck(project, no_wc)
    sysfile.write_text(src[:src.index("[kernel.latency]")] + src[src.index("[build]"):], encoding="utf-8")
    no_cost = run("realtime", project, "--strict")
    assert no_cost["status"] == "conditional" and no_cost["latency"]["status"] == "unknown"
    assert "SS.cfgLatency0" not in no_cost["transitive_axioms"]
    run("realtime", project, "--check", "--require-latency", error="SS427")
    print("PASS deadline and latency are independent, missing inputs stay unknown", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="SSRTOS cycle bounds ") as d:
        exercise(Path(d))
