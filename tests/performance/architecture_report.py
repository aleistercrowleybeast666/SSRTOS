"""Replay the architecture matrix, recompute each envelope, and try invalid inputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/host"))
from editor import run
from latency import ceil_ns
from realtime_report import save

SCENARIOS = ROOT / "proof/targets.toml"
OPTIONS = ("--matrix", "--require-latency", "--strict")
CPUS = {"cortex-" + c for c in ("m0", "m0plus", "m1", "m3", "m4", "m7", "m23",
                                "m33", "m35p", "m52", "m55", "m85", "r5", "r52")} | {"rv32imac", "rv64imac"}


def demand(irqs, x):
    total = 0
    for irq in irqs:
        whole, extra = divmod(x + irq["jitter"], irq["period"])
        total += (irq["carry"] + whole + bool(extra)) * irq["cost"]
    return total


def check(spec, target, row, axioms):
    cpu = target["cpu"]
    i, arch, costs, irq = (row[k] for k in ("index", "architecture", "latency", "interference"))
    p = spec["profiles"][target["profile"]]
    assert not row["firmware_port_checked"] and not row["hardware_time_proven"]
    assert cpu == row["cpu"] and row["profile"] == target["profile"]
    assert row["status"] == costs["status"] == "conditional"
    assert costs["declared"] == p["bounds"] and irq["arrivals"] == p["irqs"]
    period, rem = divmod(p["core_hz"], 500)
    counts, mod = divmod(p["source_hz"], 500)
    assert rem == mod == 0 and period == costs["cycles_per_tick"]
    assert counts == costs["timer_counts_per_tick"] and costs["tick_hz"] == 500
    assert period * p["source_hz"] == counts * p["core_hz"]
    upper = sum(v for k, v in p["bounds"].items() if k.endswith("_cycles"))
    base = upper - p["bounds"]["higher_irq_cycles"]
    assert upper == costs["edge_response_cycles"] < period
    assert base == irq["non_irq_cycles"] and upper - base == irq["irq_allowance_cycles"]
    assert demand(p["irqs"], upper) == irq["cycles_at_limit"] <= upper - base
    # Deliberately exhaustive over integers. This doesn't reuse the CLI's iteration.
    least = next(t for t in range(base, upper+1) if base + demand(p["irqs"], t) <= t)
    assert least == irq["least_fixed_point_cycles"] == base + demand(p["irqs"], least)
    hz = p["bounds"]["min_cpu_hz"]
    assert ceil_ns(period + least - 1, hz) == irq["stop_ns"]
    assert irq["stop_ns"] <= costs["stop_ns"] == ceil_ns(period + upper - 1, hz)
    assert costs["stop_ns"] <= p["bounds"]["stop_limit_ns"]
    for name in ("Timer", "Delay", "Latency", "Interference", "Response"):
        assert f"SS.cfg{name}{i}" in axioms
    if cpu.startswith("cortex-m"):
        assert costs["systick_reload"] == counts - 1 and counts == period
        implemented = target["implemented_bits"]
        bits = target["preempt_bits"]
        assert implemented == arch["nvic_bits"] and bits == arch["effective_group_bits"]
        svc, tick, pend = arch["svc_tick_pendsv"]
        for raw in range(256):
            level = (raw >> (8-implemented)) >> (implemented-bits)
            if raw in (64, 128, 255):
                assert level == {64: svc, 128: tick, 255: pend}[raw]
            assert level <= pend
        assert svc < tick < pend
        frame = arch["max_context_bytes"]
        assert frame == (100+104+4 if p["bounds"]["fpu_cycles"] else 36+32+4)
        assert frame + spec["stack_used_bytes"] + spec["stack_reserve_bytes"] <= arch["thread_stack_bytes"]
        assert f"SS.cfgContext{i}" in axioms
    else:
        assert costs["systick_reload"] is None
        bits = target["counter_bits"]
        horizon = spec["horizon_ticks"]
        assert arch["counter_usable_bits"] == bits and arch["horizon_ticks_from_zero"] == horizon
        for k in range(horizon+1):
            assert k*counts + upper*counts//period < (k+1)*counts < (1 << bits)
        assert f"SS.cfgCounter{i}" in axioms and not arch["wrap_supported"]
        if "gic" in target:
            g = target["gic"]
            shift = 8 - g["group_bits"]
            assert g == arch["gic"] and g["timer"] < g["mask"]
            assert g["timer"] >> shift < g["ordinary"] >> shift
            assert f"SS.cfgGic{i}" in axioms
        assert arch["checks_split_update"] == (cpu == "rv32imac")


def negative(base, project):
    # Isolate the SDK copy. Never edit the user's proof files or execute a changed proof body.
    root = base / "sdk"
    (root / "arch/arm").mkdir(parents=True)
    (root / "arch/arm/entry.S").touch()
    (root / "proof").mkdir()
    for name in ("SSArch", "SSClock", "SSRealtime"):
        shutil.copyfile(ROOT / f"proof/{name}.lean", root / f"proof/{name}.lean")
    original = os.environ.get("SSRTOS_SDK")
    try:
        os.environ["SSRTOS_SDK"] = str(root)
        raw = SCENARIOS.read_text(encoding="utf-8")
        errors = [
            ("stack_used_bytes = 512", "stack_used_bytes = 2000"),
            ("preempt_bits = 4", "preempt_bits = 1"),
            ("implemented_bits = 2", "implemented_bits = 3"),
            ('cpu = "cortex-m7"', 'cpu = "cortex-m4"'),
            ("mask = 240", "mask = 64"),
            ("ordinary = 128", "ordinary = 65"),
            ("higher_irq_cycles = 2000\n", "higher_irq_cycles = 100\n"),
            ("counter_bits = 32", "counter_bits = 64"),
            ("horizon_ticks = 1000", "horizon_ticks = 10000000"),
            ("period = 16000", "period = 0"),
        ]
        for old, changed in errors:
            assert old in raw
            (root / "proof/targets.toml").write_text(raw.replace(old, changed, 1), encoding="utf-8")
            run("realtime", project, *OPTIONS, error="SS429")
        (root / "proof/targets.toml").write_text(raw.replace("source_hz = 25000000", "source_hz = 25000001"),
                                                encoding="utf-8")
        run("realtime", project, *OPTIONS, error="SS428")
        print("PASS 11 refused IRQ, timer, GIC, NVIC and stack scenarios", flush=True)
    finally:
        if original is None:
            del os.environ["SSRTOS_SDK"]
        else:
            os.environ["SSRTOS_SDK"] = original


def generate(base, checking):
    project = base / "jobs"
    project.mkdir()
    for name in ("hardware.toml", "system.toml", "control.c"):
        shutil.copyfile(ROOT / "examples/realtime" / name, project / name)
    run("realtime", project, *OPTIONS, "--check", error="SS426")
    negative(base, project)
    data = run("realtime", project, *OPTIONS)
    run("realtime", project, "--check", error="SS426")
    assert data == run("realtime", project, *OPTIONS, "--check")
    model = data["matrix"]
    spec = tomllib.loads(SCENARIOS.read_text(encoding="utf-8"))
    assert hashlib.sha256(SCENARIOS.read_bytes()).hexdigest() == model["scenarios_sha256"]
    assert data["status"] == data["deadline_status"] == "conditional" and data["deadline_certificates"] == 2
    axioms = data["transitive_axioms"]
    assert len(axioms) == data["theorems"]
    assert set().union(*map(set, axioms.values())) <= {"propext", "Classical.choice", "Quot.sound"}
    for name in ("rtWrapForward", "rtWrapFuture", "rtSpacedCount", "rtSplitCompare", "rtCompareNoDrift",
                 "rtStableHighRead", "rtSpuriousIgnored", "rtIrqExact", "rtResponseSound"):
        assert "SS." + name in axioms
    assert {v["cpu"] for v in model["targets"]} == CPUS
    lines = ["# 跨架构时间契约重放", "",
             "这是参考条件的算术检查。按[示例工程](../examples/realtime)的 500 Hz 系统节拍、80 ms 任务周期、最小静态栈和预算，"
             "分别代入[场景参数](../proof/targets.toml)。每个场景假设两种中断源。数值不能用来给处理器性能排名。"
             "相同行使用了相同的假设。每一行都没有证明实际硬件的成本。", "",
             f"一次 Lean 检查共 {data['theorems']} 条定理，含通用模型、工程及 {len(CPUS)} 组场景。"
             "表中的最小不动点是中断负载递推下的边沿响应上界。最后两列都包含等待采样的时间。"
             "前者采用递推结果，后者使用原先预留的全部中断成本。", "",
             "| 架构场景 | 计时源 | 核心 / 计时 MHz | 最小不动点周期 | 递推停止界 ns | 预留停止界 ns |",
             "|---|---|---:|---:|---:|---:|"]
    summaries = []
    for target, row in zip(spec["targets"], model["targets"], strict=True):
        check(spec, target, row, axioms)
        cpu = row["cpu"]
        label = cpu.upper() if cpu.startswith("rv") else cpu.replace("cortex-m", "Cortex-M").replace("cortex-r", "Cortex-R").replace("plus", "+").replace("35p", "35P")
        a, q, l = row["architecture"], row["interference"], row["latency"]
        lines.append(f"| {label} | {a['timer']} | {l['nominal_cpu_hz']//1000000} / {l['source_hz']//1000000} "
                     f"| {q['least_fixed_point_cycles']:,} | {q['stop_ns']:,} | {l['stop_ns']:,} |")
        summaries.append({"cpu": cpu, "profile": row["profile"], "index": row["index"],
                          "architecture": a, "interference": q, "timer_counts": l["timer_counts_per_tick"],
                          "reserved_stop_ns": l["stop_ns"], "hardware_time_proven": False})
    lines += ["", "独立复查对每行逐个整数枚举可能的最小不动点。对 M 系列还枚举全部 256 个优先级编码。"
              "对 R 系列和 RISC-V 复核计数器范围、截止值和屏蔽条件。"
              "跨架构表只带入作业需求，不自动判定各平台能否执行同一个二进制或容纳相同外设。", "",
              "复现与适用条件见[架构验证说明](ARCHITECTURE_TIMING.md)。"
              "精简的[可机读记录](../tests/performance/results/architecture.json)包含源文件摘要，"
              "完整报告及逐项公理见本地生成目录 `.ss/realtime-matrix`。"]
    out = {"inputs": data["inputs"], "theorems": len(axioms), "matrix": summaries, "scope": model["scope"],
           "scenarios_sha256": model["scenarios_sha256"], "model_sha256": model["model_sha256"],
           "verified_protected": False, "implementation_proven": False}
    save(ROOT / "docs/ARCHITECTURE_TARGETS.md", "\n".join(lines) + "\n", checking)
    save(ROOT / "tests/performance/results/architecture.json",
         json.dumps(out, sort_keys=True, indent=2) + "\n", checking)
    run("clean", project)
    assert not (project / ".ss/realtime-matrix").exists()
    print(f"PASS {len(CPUS)} timing scenarios, {len(axioms)} Lean theorems, replay and independent arithmetic")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions required")
    with tempfile.TemporaryDirectory(prefix="SSRTOS architecture ") as tmp:
        generate(Path(tmp), args.check)
