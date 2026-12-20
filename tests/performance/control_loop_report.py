"""Reconstruct the 1 kHz port benchmark from SSJ1 and the software plant."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
HARDWARE = ROOT/"tests/hardware"
sys.path.insert(0, str(HARDWARE))
import control_loop

DOC = ROOT/"docs/CONTROL_LOOP.md"
MODELS = {"f407ve": "STM32F407VET6", "g474rc": "STM32G474RCT6"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(board, tag):
    name = f"{board}-control_loop-{tag}.json"
    data = json.loads((HARDWARE/"results"/name).read_bytes())
    pre, o = data["program"], data["observation"]
    require(data["hardware"] and pre["model"] == o["model"] == MODELS[board] and pre["verified"]
            and o["matched_elf"] and pre["elf"] == o["elf"] and pre["status"] == "STANDARD"
            and o["cfsr"] == 0 and o["systick_load"] == 7999 and o["halted_for_sampling"]
            and o["trace_reserved"] == 2848 + 2 * 44 and o["ram_reserved"] > o["trace_reserved"]
            and set(o["apps"]) == {"plant", "control"}
            and all(re.fullmatch(r"[a-f0-9]{64}", h) for h in o["apps"].values()), name)
    control_loop.replay(o, 16_000_000)
    require(o["dispatches_per_job"] == (2 if tag == "baseline" else 1), name)
    return name, o


def compare():
    rows = []
    checks = []
    series = {}
    for board, model in MODELS.items():
        old_file, old = read(board, "baseline")
        new_file, new = read(board, "cycles")
        require(old["apps"] == new["apps"] and old["elf"] != new["elf"]
                and old["ram_reserved"] == new["ram_reserved"], "different workload or RAM")
        series[board] = []
        for title, task in (("模拟采样", 0), ("控制计算", 1), ("采样起点至控制完成", None)):
            def elapsed(record):
                if task is None:
                    return record["sample_to_completion"]
                return record["grouped"][task]["elapsed_cycles"]

            a, b = elapsed(old), elapsed(new)
            require(a["count"] == b["count"] == 32, "incomplete series")
            maximum = b["maximum"]
            change = (maximum - a["maximum"]) / a["maximum"]
            series[board].append((a, b))
            rows.append(f'|{model}|{title}|{a["maximum"]:,}|{b["minimum"]:,} / {b["median_low"]:,} / '
                        f'{maximum:,}|{change:+.1%}|{maximum / 16:.3f}|')
        for label, name, obs in (("调整前", old_file, old), ("调整后", new_file, new)):
            state = obs["controller"]
            checks.append(f'|[{model} · {label}](../tests/hardware/results/{name})|'
                          f'{obs["dispatches_per_job"]}|{obs["flash_programmed"]:,}|'
                          f'{obs["ram_reserved"]:,}|{state["rounds"]:,}|{state["limited"]:,}|'
                          f'{state["checksum"]}|')
    return rows, checks, series


def progress():
    rows = []
    for board, model in MODELS.items():
        if not (HARDWARE / "results" / f"{board}-control_loop-progress.json").exists():
            continue
        start, before = read(board, "cycles")
        name, after = read(board, "progress")
        initial, latest = (json.loads((HARDWARE / "results" / path).read_bytes())["program"]
                           for path in (start, name))
        require(initial == latest, "different initial Flash verification")
        seconds, delta = control_loop.progress(before, after)
        now = after["controller"]
        rows.append(f'|[{model}](../tests/hardware/results/{name})|{seconds:,}|{delta:,}|'
                    f'{delta/seconds:,.1f}|{now["rounds"]:,}|{now["limited"]:,}|{now["checksum"]}|')
    if not rows:
        return ""
    return f"""## 运行后再次读取控制状态

|复查记录|主机间隔 s|新增轮次|平均轮次 / s|累计轮次|累计限幅|累计校验值|
|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(rows)}

平均轮次按新增轮次除以主机整秒间隔估算。1 kHz 是标称配置目标。两块板使用独立的内部时钟，两次读数都包含短暂停核和调试器通信开销。这个比值不能用于校准振荡器或判断逐周期抖动。

两次读取之间没有重新烧录。离线模型重算后一次的采样位置、输出、积分、限幅次数和累积校验，两个故障码仍为零。冻结的 SSJ1 摘要须保持相同。因此这里统计的是控制状态的进展，耗时分布仍只使用最初 32 轮。两个时点不足以证明每一轮都按时完成或中间绝无复位。

"""


def render():
    rows, checks, _ = compare()
    return f"""# 1 kHz 闭环的任务耗时

[运行示例](../examples/control_loop/README.md) · [端口回归](../tests/host/port_schedule.py) · [SSJ1 采样范围](JOB_TRACE.md)

两块 M4 都使用 16 MHz 内部时钟、2 kHz 系统节拍和两个独立 MPU 应用。前 500 µs 计算模拟对象并发送当前采样，后 500 µs 运行整数 PI，发布命令并喂软件看门狗。没有实际传感器和执行器。每个版本在每块板上记录 32 轮，共 256 次任务完成。每次都在所属窗口内完成，没有跨节拍。

## 每轮花了多少时间

|芯片|区间|原最大周期|现最小 / 中位 / 最大周期|最大值变化|现最大值按标称时钟折算 µs|
|---|---|---:|---:|---:|---:|
{chr(10).join(rows)}

任务耗时从首次分派到完成服务主体结束。最后一项直接对同一轮的两个时间戳求差，含两个窗口之间的调度和等待。各行最大值可能出现在不同轮次，不能相加。DWT 在睡眠时可能暂停，频率没有校准。这里没有测量中断抵达前的时间，也没有证明物理 WCET。

## 为什么分派次数下降

[原实现](https://github.com/aleistercrowleybeast666/SSRTOS/tree/d122c89fa97a4fcc4a161168dcc4576451595649)每次向端口成功交付数据都会请求 PendSV。两个线程按时间窗主动读取状态，消息到达时没有阻塞的读者，因而每次都重新选中原线程。现在按等待键匹配已交付路由，只有确实唤醒了线程才为本次写入请求调度。有读者等待且仅部分订阅者收到消息时，仍须立即调度。

|原始记录|每次任务分派数|HEX 有效 B|RAM 预留 B|读回时控制轮次|累计限幅次数|累计校验值|
|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(checks)}

每块板前后两版的 `plant` 和 `control` 二进制摘要分别相同。表中的 RAM 含 SSJ1 记录与临时槽共 2,936 B。普通示例关闭周期记录。实际读回时机不同，控制轮次不用于估算吞吐率。两个故障码都为零。首次 64 次作业完成后周期记录冻结，SWD 读取时短暂停核，结束后恢复。F407 基线曾重新读取相同的冻结记录。

{progress()}[离线检查器](../tests/hardware/control_loop.py)独立计算控制输出和积分项，核对序号、采样时刻、限幅次数和累积值。另从原始 SSJ1 重新计算统计量，核对首轮及之后每轮的系统调用次序。运行以下命令无需探针。

```powershell
python tests/performance/control_loop_report.py --check
python tests/host/bench.py
```
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    doc = render()
    if args.check:
        require(doc == DOC.read_text(encoding="utf-8"), "control loop report needs regeneration")
    else:
        DOC.write_text(doc, encoding="utf-8", newline="\n")
    count = sum((HARDWARE / "results" / f"{b}-control_loop-progress.json").exists() for b in MODELS)
    print(f"PASS 256 job measurements, {4 + count} control histories and matching application binaries")
