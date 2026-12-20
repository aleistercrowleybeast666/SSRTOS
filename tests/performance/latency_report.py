"""Check or render the non-MPU periodic M4 latency comparison. No probe access."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
HARDWARE = ROOT / "tests/hardware"
sys.path.insert(0, str(HARDWARE))
import latency

BOARDS = {"f407ve": "STM32F407VET6", "g474rc": "STM32G474RCT6"}
DOC = ROOT / "docs/LATENCY.md"
LABEL = {"gap": "普通节拍的工作中断间隔", "wake": "到期唤醒", "notify": "通知到恢复"}


def check_negative(obs):
    failures = []
    for key, value in (("systick_load", 16000), ("matched_elf", False), ("cfsr", 1),
                       ("raw_sha256", "00"*32), ("count", 255), ("physical_wcet_proven", True),
                       ("halted_for_sampling", False), ("frequency_measured", True)):
        failures.append(obs | {key: value})
    for col in range(4):
        bad = deepcopy(obs)
        bad["samples"][255][col] = 0
        failures.append(bad)
    for name in LABEL:
        bad = deepcopy(obs)
        bad["metrics"][name]["max"] += 1
        failures.append(bad)
    for record in failures:
        try:
            latency.replay(record)
        except ValueError:
            continue
        raise AssertionError("accepted an altered latency record")
    return len(failures)


def read(board, suffix, case="latency"):
    path = HARDWARE / "results" / f"{board}-{case}-{suffix}.json"
    doc = json.loads(path.read_bytes())
    flash = doc["program"]
    result = doc["observation"]
    latency.check(doc["hardware"] and flash["verified"] and flash["status"] == "STANDARD"
                  and flash["elf"] == result["elf"] and flash["model"] == result["model"] == BOARDS[board]
                  and result.get("format") == "SSL2" and result["test"] == "bench_" + case, "unexpected board or firmware")
    latency.check(result["source_sha256"] == hashlib.sha256((HARDWARE/"stand/latency.c").read_bytes()).hexdigest(),
                  "workload differs from captured source")
    latency.replay(result)
    return result


def comparison(history, stack):
    return f"""## 中间版本的各项最大周期

|版本|普通节拍间隔|到期唤醒|通知到恢复|
|---|---:|---:|---:|
{chr(10).join(history)}

第一步减少普通节拍的干扰，但两块板的到期唤醒都变慢。第二步将等待截止时间和永久阻塞标记分开存储，从等待队列直接移入就绪队列。最终版本还简化了单槽队列和启动栈填充。受代码布局等因素影响，各步骤收益不能相加。

## 同一负载启用精简异常栈

|芯片|Flash 变化 B|RAM 变化 B|低地址连续未变 B|变动后缀 B|
|---|---:|---:|---:|---:|
{chr(10).join(stack)}

此表另行开启精简模式，测量代码保留 4,120 B 采样区和两份 1,024 B 应用栈。启动前填充 1,536 B 异常栈。只保存 384 位差异位图，不归档实际栈数据。变动后缀从首次观察到变化的低地址计算至栈顶。未写入的保留空间、恰巧相同的字和未出现的嵌套异常会使结果低估峰值。栈底标记只在启动与节拍检查，不能替代硬件隔离。

"""


def report(compare):
    lines = []
    intermediate = []
    stack = []
    bad = 0
    n = 0
    for board, model in BOARDS.items():
        cases = {"baseline": read(board, "baseline")}
        if compare:
            cases["cycles"] = read(board, "cycles")
            latency.check(cases["cycles"]["elf"] != cases["baseline"]["elf"], "missing updated image")
            for suffix, stage in (("direct", "无事件直接返回"), ("tcb", "压缩线程状态与唤醒路径")):
                row = read(board, suffix)
                metrics = row["metrics"]
                intermediate.append(f'|[{model} {stage}](../tests/hardware/results/{board}-latency-{suffix}.json)'
                                    f'|{metrics["gap"]["max"]}|{metrics["wake"]["max"]}|{metrics["notify"]["max"]}|')
            compact = read(board, "cycles", "compact")
            mark = compact["watermark"]
            main = cases["cycles"]
            latency.check(main["ram_reserved"]-compact["ram_reserved"] == 2560,
                          "unexpected change in static storage")
            stack.append(f'|[{model}](../tests/hardware/results/{board}-compact-cycles.json)|'
                         f'{main["flash_programmed"]} → {compact["flash_programmed"]}|'
                         f'{main["ram_reserved"]} → {compact["ram_reserved"]}|'
                         f'{mark["pattern_prefix"]}|{mark["changed_suffix"]}|')
        for suffix, obs in cases.items():
            bad += check_negative(obs)
            n += obs["count"]
            label = "基线" if suffix == "baseline" else "调整后"
            for kind, desc in LABEL.items():
                m = obs["metrics"][kind]
                v = f"{m['min']} / {m['median']:g} / {m['p99']} / {m['max']}"
                time = 1_000_000 * m["max"] / obs["cpu_hz"]
                before = cases["baseline"]["metrics"][kind]["max"]
                delta = "—" if suffix == "baseline" else f"{(m['max']/before-1)*100:+.1f}%"
                lines.append(f"|[{model} {label}](../tests/hardware/results/{board}-latency-{suffix}.json)"
                             f"|{desc}|{v}|{time:.3f}|{delta}|")
    print(f"PASS {n} measured rounds, {n*3} intervals and {bad} negative replay cases")
    details = comparison(intermediate, stack) if compare else ""
    return f"""# Standard 双线程实板响应

F407VE 和 G474RC 均使用标称 16 MHz HSI、1 kHz 周期节拍、体积优化和 LTO。两个线程各有 1,024 B 栈，优先级 2 和 9。关闭 MPU、动态对象、时间窗口和外设。每次启动采集连续 256 轮，要求每轮恰好前进两个 tick，通知值与轮次一致。任一异常会整组拒绝。两次编译使用相同[测量代码](../tests/hardware/stand/latency.c)，每个链接对应独立的 ELF 摘要及完整样本。

|芯片与版本|区间|最小 / 中位 / P99 / 最大周期|最大值 µs|最大周期变化|
|---|---|---:|---:|---:|
{chr(10).join(lines)}

{details}## 如何读这组数据

- 普通节拍的工作中断间隔取低优先级线程相邻读取 SysTick 当前值的最大间隔。从首次运行或通知返回开始，覆盖没有线程到期的第一个节拍，读到重装后半周期为止。包含循环和读寄存器的成本。
- 到期唤醒从第二个节拍的计数边界开始，到高优先级线程从 `ss_kernel_time_sleep(2)` 恢复，读取当前值为止。由周期减去当前值计算，包含计数重装相位，名义分辨率为一个时钟周期。
- 通知到恢复从低优先级线程在 `ss_comm_notify_send` 前取时开始，至高优先级线程从 `ss_comm_notify_wait` 返回后取时为止。包含写入时间戳、系统调用与切换，不包含低优先级线程之后的返回路径。
- 中位数取排序后第 128 与 129 项均值，P99 取第 254 项。调试器在采样完成后暂停读取报告，核对 ELF 加载段、时钟源和错误寄存器，然后恢复。频率按配置换算。没有外部时间基准，不能用这些最大值推导 WCET、物理中断延迟或其他负载上界。

早期 SSL1 只看刚好跨重装的相邻读数，个别样本仅 15 周期，可能在执行中断处理之前已看到重装。保留 [F407 原始试读](../tests/hardware/results/f407ve-latency-rollover.json) 和 [G474 原始试读](../tests/hardware/results/g474rc-latency-rollover.json)。上表仅使用修正后的 SSL2。

运行 `python tests/performance/latency_report.py --check` 可重算各组统计并检查样本、时钟和结果标志的反例。
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--baseline-only", action="store_true")
    args = parser.parse_args()
    text = report(not args.baseline_only)
    if args.check:
        latency.check(DOC.read_text(encoding="utf-8") == text, "latency report is stale")
    else:
        DOC.write_text(text, encoding="utf-8", newline="\n")
