"""Verify time-separated, non-halting SWD observations without contacting hardware."""
import argparse
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import re
from hardware_report import BOARDS, HARDWARE, ROOT


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def records(board):
    directory = HARDWARE / "results"
    paths = [directory / f"{board}-soak.json", *directory.glob(f"{board}-soak-*.json")]
    return sorted([(p.name, json.loads(p.read_bytes())) for p in paths],
                  key=lambda r: r[1]["observation"]["observed_utc"])


def stamp(row):
    t = datetime.fromisoformat(row["observed_utc"])
    require(row["observed_utc"].endswith("Z"), "UTC required")
    return t


def validate(board, entries):
    model, mhz = BOARDS[board]
    n = 3 if board == "h743zi" else 4
    require(len(entries) >= 2 and entries[0][0] == f"{board}-soak.json", "missing initial observation")
    first = entries[0][1]
    image = first["program"]
    ident = ("model", "board", "elf", "idcode", "cpuid", "flash_kib_observed")
    require(image["verified"] and image["model"] == model and image["status"] == "STANDARD"
            and re.fullmatch(r"[0-9a-f]{64}", image["elf"]), "wrong image")
    start = stamp(image)
    prev_t, ticks, rounds = start, 0, 0
    rows = []
    for name, payload in entries:
        obs = payload["observation"]
        require(payload["hardware"] and payload["program"] == image
                and all(image[k] == obs[k] for k in ident), "target or flash record changed")
        require(obs["test"] == "bench_core" and obs["result"] == "PASS" and obs["matched_elf"]
                and not obs["halted_before_sampling"] and not obs["halted_for_snapshots"]
                and not obs["cfsr"] and obs["systick_load"] == mhz * 1000 - 1
                and obs["vtor"] == "0x8000000"
                and obs["status_address"] == first["observation"]["status_address"]
                and len(obs["coherent_samples"]) == 2 and min(obs["coherent_samples"]) >= 2,
                f"inconsistent or halted observation {name}")
        when = stamp(obs)
        elapsed = int((when - start).total_seconds())
        wall = int((when - prev_t).total_seconds())
        require(wall > 0, f"date order {name}")
        a, b = obs["snapshots"]
        for snap in (a, b):
            require(set(snap) == {"ticks", "rounds", "work"} and
                    all(type(v) is int and 0 <= v < 2**32 for v in snap.values()), f"counter {name}")
            require(snap["ticks"] == n * snap["rounds"] + 2, f"unexpected tick / round ratio {name}")
        require(ticks < a["ticks"] < b["ticks"] and rounds < a["rounds"] < b["rounds"],
                f"restart or reversed progress {name}")
        for k in a:
            require((b[k] - a[k]) % 2**32 == obs["delta"][k] > 0, f"missing progress {name}")
        # The USB sampling window has a small transport overhead. Wall stamps
        # are rounded to seconds. Tolerance is a test policy, not calibration.
        require(abs(obs["delta"]["ticks"] - 1000 * obs["interval_s"]) <= 500,
                f"unexpected snapshot spacing {name}")
        for dt, count in [(wall, b["ticks"] - ticks), (elapsed, b["ticks"])]:
            require(abs(count - 1000 * dt) <= 2000 + 30 * dt, f"time discontinuity {name}")
        prev_t, ticks, rounds = when, b["ticks"], b["rounds"]
        rows.append((name, obs["observed_utc"], elapsed, ticks, rounds, b["work"]))
    return rows


def reject_mutations():
    for board in BOARDS:
        clean = records(board)
        validate(board, clean)
        for key, value in (("halted_for_snapshots", True), ("matched_elf", False),
                           ("cfsr", 1), ("coherent_samples", [1, 8]), ("elf", "0" * 64),
                           ("observed_utc", "2099-01-01T00:00:00Z"),
                           ("snapshots", clean[0][1]["observation"]["snapshots"])):
            bad = deepcopy(clean)
            bad[-1][1]["observation"][key] = value
            try:
                validate(board, bad)
            except ValueError:
                continue
            raise AssertionError(f"accepted changed {key}")


def generate():
    lines = ["# 三板持续运行观察", "",
             "每轮执行一次线程抢占、整数及浮点寄存器核对、队列收发、递归互斥、信号量、事件和通知检查。"
             "低优先级线程不主动让出。程序在出错时记录错误并停止提交成功轮次。"
             "测试使用周期节拍 1 kHz 的普通镜像，未配置输出引脚。", "",
             "每组记录含两个不停核采样窗口，下表列出第二个窗口最后一次完整提交。"
             "时间从烧录记录的 UTC 算起，包含连接及读取开销。work 是按 32 位回绕的低优先级工作计数。"]
    for board, (model, _) in BOARDS.items():
        items = records(board)
        rows = validate(board, items)
        flash = items[0][1]["program"]
        lines += ["", f"## {model}", "",
                  f"启动记录 {flash['observed_utc']}，固件 ELF 摘要前缀 `{flash['elf'][:16]}`。", "",
                  "| UTC 记录 | 已过秒数 | tick | 成功轮次 | work |", "|---|---:|---:|---:|---:|"]
        for filename, ts, dur, ticks, rounds, work in rows:
            lines.append(f"| [{ts}](../tests/hardware/results/{filename}) | {dur:,} | "
                         f"{ticks:,} | {rounds:,} | {work:,} |")
    lines += ["", "## 复核方法与范围", "",
              "运行 `python tests/performance/soak_report.py --check`。复核器逐次比较程序、芯片、采样方式、"
              "故障状态、计数差值及相邻和累计的 UTC 时间。该负载在本次 M4 和 M7 配置下"
              "分别每 4 和 3 tick 提交一次，首次等待 2 tick。要求这一观测关系在各快照成立。"
              "主机计时容差为 3% 加 2 秒，组内间隔容差为 0.5 秒。"
              "脚本还会在内存中修改七项条件，检查错误报告被拒绝。", "",
              "这些采样能表明固件在各个观测点的状态与持续运行相符。两次读取之间的每一条指令没有被连续记录，"
              "不能排除所有瞬态异常，也不能据此推导失效率、精确时钟频率或 WCET。"
              "实际复测流程见[台架说明](../tests/hardware/README.md)。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    reject_mutations()
    output = ROOT / "docs/SOAK.md"
    rendered = generate()
    if args.check:
        require(output.read_text(encoding="utf-8") == rendered, "soak report needs regeneration")
    else:
        output.write_text(rendered, encoding="utf-8", newline="\n")
    print("PASS continuous progress at", sum(len(records(b)) for b in BOARDS), "observations, 21 negative cases")
