"""Regenerate each conditional M4/M7 certificate and cross-check its public claims."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

from hardware_report import BOARDS, ROOT, validated

sys.path.insert(0, str(ROOT / "tests/host"))
from latency import crosscheck, prepare, run

RESULTS = ROOT / "tests/performance/results"


def save(path, data, check):
    if check:
        if path.read_text(encoding="utf-8") != data:
            raise ValueError(f"stale timing data in {path.name}")
    else:
        path.write_text(data, encoding="utf-8", newline="\n")


def capture(project, board, check):
    options = ("--require-latency", "--strict")
    report = run("realtime", project, *options)
    if report != run("realtime", project, *options, "--check"):
        raise ValueError("fresh Lean replay disagrees with the first run")
    crosscheck(project, report)
    if (report["deadline_certificates"] != 2 or report["minimum_certificates"] != 2
            or report["theorems"] != len(report["transitive_axioms"])):
        raise ValueError("incomplete set of obligations")
    for r, low, demand in zip(report["timing"]["rows"], [12, 14], [4, 10], strict=True):
        assert r["gross_supply_ticks"] == low
        assert r["known_demand_ticks"] == demand and r["reserve_ticks"] == 4
    # The complete machine-specific replay lives in the generated project.
    # Keep only deterministic fields, including the hash of the theorem text.
    visible = {k: v for k, v in report.items() if k not in ("lean", "log_sha256", "flags")}
    visible["lean_commit"] = report["lean"].split("commit ")[1].split(",")[0]
    save(RESULTS / f"realtime-{board}.json",
         json.dumps(visible, sort_keys=True, indent=2, ensure_ascii=False) + "\n", check)
    print(f"PASS {board} independent replay, {report['theorems']} theorems", flush=True)
    return visible


def generate(base, check):
    lines = ["# M4 和 M7 的时间契约", "",
             "表中使用同一份[双任务样例](../examples/realtime/system.toml)。校验程序生成各目标的两份配置，"
             "分别运行 Lean、重放证书，并在 Python 中独立核算周期、向上取整及分段执行上界。"
             "时钟下界和各项成本是演示假设。芯片是否满足这些假设仍须独立论证。", "",
             "| 目标 | 标称 / 假设最低 MHz | 重装值 | 边沿响应周期 | 采样加响应周期 | 条件上界 ns |",
             "|---|---:|---:|---:|---:|---:|"]
    rows = {}
    for board, (model, mhz) in BOARDS.items():
        r = capture(prepare(board, "realtime", base), board, check)
        assert r["mcu"] == model
        v = r["latency"]
        assert v["nominal_cpu_hz"] == mhz * 1_000_000 and v["tick_hz"] == 500
        cost = v["declared"]
        lines.append(f"| [{model}](../tests/performance/results/realtime-{board}.json) · {r['cpu']} "
                     f"| {mhz} / {cost['min_cpu_hz']//1_000_000} | {v['systick_reload']:,} "
                     f"| {v['edge_response_cycles']:,} | {v['stop_cycles']:,} | {v['stop_ns']:,} |")
        rows[board] = r
    lines += ["", "低优先级任务在 32 tick 时限内最少分到 14 tick。扣除 4 tick 的中断和内核预留后，"
              "10 tick 恰好覆盖两个任务的执行和一次阻塞。这里没有额外余量。"
              "H743 的示例将成本周期数与最低频率同时乘四，仅开启指令缓存。对上表所有目标，"
              "响应须严格早于下一节拍，采样加响应须不超过 4,000,000 ns。", "",
              "## 每个补充周期的有条件执行上界", "",
              "以下为模型中最多四个连续执行片段的累计上界。每片段须满足跨节拍扣费契约，"
              "分段数由使用者声明，无法单靠配置证明该分段数成立。", "",
              "| 目标 | 采样线程 6 tick | 控制线程 8 tick | 应用 16 tick |",
              "|---|---:|---:|---:|"]
    for r in rows.values():
        values = " | ".join(f"{int(e['ns_decimal']):,} ns" for e in r["latency"]["epoch_bounds"])
        lines.append(f"| {r['mcu']} | {values} |")
    lines += ["", "## 另一组实板负载的观测值", "",
              "对照[周期基准](PERFORMANCE_HARDWARE.md)的 1 kHz 镜像。下表使用独立的 32 次原始样本，"
              "重新校验采集摘要，列出最小和最大周期数。采集窗口互有重叠，不能相加。"
              "它与 500 Hz 的证明样例负载及缓存设置不同，不能以此为样例填入 WCET。", "",
              "| 目标 | tick_body | switch | budget_stop |", "|---|---:|---:|---:|"]
    for b, (model, mhz) in BOARDS.items():
        data = validated(b, model, mhz)["metrics"]
        values = [f"{data[k]['min']:,}–{data[k]['max']:,}" for k in ("tick_body", "switch", "budget_stop")]
        lines.append(f"| {model} | " + " | ".join(values) + " |")
    lines += ["", "运行 `python tests/performance/realtime_report.py --check` 重放并比对以上记录。"
              "模型、假设和失败判据见[实时性验证](REALTIME.md)。"]
    save(ROOT / "docs/REALTIME_TARGETS.md", "\n".join(lines) + "\n", check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    if not __debug__:
        raise SystemExit("enable Python assertions")
    with tempfile.TemporaryDirectory(prefix="SSRTOS schedule ") as folder:
        generate(Path(folder), options.check)
