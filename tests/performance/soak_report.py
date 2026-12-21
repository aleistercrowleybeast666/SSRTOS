"""Verify time-separated, non-halting SWD observations without contacting hardware."""
import argparse
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from hardware_report import BOARDS, HARDWARE, ROOT


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def records(board, campaign="soak"):
    require(board in BOARDS and campaign in ("soak", "endurance"), "invalid observation series")
    directory = HARDWARE / "results"
    paths = [directory / f"{board}-{campaign}.json", *directory.glob(f"{board}-{campaign}-*.json")]
    return sorted([(p.name, json.loads(p.read_bytes())) for p in paths],
                  key=lambda r: r[1]["observation"]["observed_utc"])


def stamp(row):
    t = datetime.fromisoformat(row["observed_utc"])
    require(row["observed_utc"].endswith("Z"), "UTC required")
    return t


def gaps(board):
    declarations = json.loads((ROOT / "tests/performance/results/soak-gaps.json").read_bytes())
    require(all(item["board"] in BOARDS and item["finding"] == "counter_regression"
                and item["cause"] == "unknown" for item in declarations), "invalid discontinuity record")
    items = [row for row in declarations if row["board"] == board]
    require(len(items) == len({row["after"] for row in items}), "duplicate discontinuity")
    return {row["after"]: row for row in items}


def digest(payload):
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def validate(board, entries, discontinuities=None, *, campaign="soak"):
    """Strict by default. A recorded counter regression ends, never extends, a run."""
    remaining = dict(discontinuities or {})
    model, mhz = BOARDS[board]
    n = 3 if board == "h743zi" else 4
    if campaign == "short":
        # D19a is an earlier independent reference for this workload. Keep
        # the original four-tick F407 criterion for soak/endurance archives.
        old = json.loads((ROOT / "tests/acceptance/checkpoints/D19a.json").read_bytes())
        origin = old["runs"][board + "-core"]["observation"]
        n = {"f407ve": 3, "g474rc": 4, "h743zi": 3}[board]
        require(origin["model"] == model and origin["test"] == "bench_core" and origin["result"] == "PASS"
                and len(origin["snapshots"]) == 2 and all(s["ticks"] == n * s["rounds"] + 2
                for s in origin["snapshots"]), "changed D19a reference")
    require(campaign in ("soak", "endurance", "short") and (campaign == "soak" or not discontinuities),
            "invalid series or exception")
    require(len(entries) >= 2 and entries[0][0] == f"{board}-{campaign}.json", "missing initial observation")
    require(all(re.fullmatch(f"{board}-{campaign}-[a-z][a-z0-9_-]{{0,30}}[.]json", name)
                for name, _ in entries[1:]), "unexpected sample filename")
    first = entries[0][1]
    image = first["program"]
    ident = ("model", "board", "elf", "idcode", "cpuid", "flash_kib_observed")
    require(image["verified"] and image["model"] == model and image["status"] == "STANDARD"
            and re.fullmatch(r"[0-9a-f]{64}", image["elf"]), "wrong image")
    start = stamp(image)
    prev_t, ticks, rounds = start, 0, 0
    rows = []
    previous = None
    segment = 1
    baseline, base_ticks = start, 0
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
        require(a["ticks"] < b["ticks"] and a["rounds"] < b["rounds"],
                f"restart or reversed snapshots inside {name}")
        boundary = remaining.pop(name, None)
        if boundary:
            require(previous is not None and previous[0] == boundary["before"]
                    and digest(previous[1]) == boundary["before_sha256"]
                    and digest(payload) == boundary["after_sha256"],
                    f"unexpected boundary or modified discontinuity records {name}")
            require(b["ticks"] < ticks and b["rounds"] < rounds
                    and b["ticks"] <= 1030 * wall + 2000, f"invalid counter regression {name}")
            segment += 1
            # We do not know the time of the discontinuity. Count wall time
            # only from this new observation, not from the original flash.
            baseline, base_ticks = when, b["ticks"]
        else:
            require(ticks < a["ticks"] and rounds < a["rounds"],
                    f"restart or reversed progress {name}")
        for k in a:
            require((b[k] - a[k]) % 2**32 == obs["delta"][k] > 0, f"missing progress {name}")
        # The USB sampling window has a small transport overhead. Wall stamps
        # are rounded to seconds. Tolerance is a test policy, not calibration.
        require(abs(obs["delta"]["ticks"] - 1000 * obs["interval_s"]) <= 500,
                f"unexpected snapshot spacing {name}")
        duration = int((when - baseline).total_seconds())
        if not boundary:
            for dt, count in [(wall, b["ticks"] - ticks), (duration, b["ticks"] - base_ticks)]:
                require(abs(count - 1000 * dt) <= 2000 + 30 * dt, f"time discontinuity {name}")
        previous = name, payload
        prev_t, ticks, rounds = when, b["ticks"], b["rounds"]
        rows.append((name, obs["observed_utc"], elapsed, segment, duration, ticks, rounds, b["work"]))
    require(not remaining, "missing declared discontinuity")
    return rows


def reject_mutations():
    for board in BOARDS:
        clean = records(board)
        validate(board, clean, gaps(board))
        for key, value in (("halted_for_snapshots", True), ("matched_elf", False),
                           ("cfsr", 1), ("coherent_samples", [1, 8]), ("elf", "0" * 64),
                           ("observed_utc", "2099-01-01T00:00:00Z"),
                           ("snapshots", clean[0][1]["observation"]["snapshots"])):
            bad = deepcopy(clean)
            bad[-1][1]["observation"][key] = value
            try:
                validate(board, bad, gaps(board))
            except ValueError:
                continue
            raise AssertionError(f"accepted changed {key}")
        if gaps(board):
            # An absent event record must fail closed. A new event record
            # cannot turn a normal pair into a reported restart.
            for malformed in ({}, {**gaps(board), "absent.json": {}},
                              {name: {**event, "after_sha256": "0" * 64}
                               for name, event in gaps(board).items()}):
                try:
                    validate(board, clean, malformed)
                except ValueError:
                    continue
                raise AssertionError("accepted unrecorded reset or invalid discontinuity")
            a, b = clean[:2]
            synthetic = {b[0]: dict(before=a[0], before_sha256=digest(a[1]), after_sha256=digest(b[1]))}
            try:
                validate(board, clean[:2], synthetic)
            except ValueError:
                continue
            raise AssertionError("accepted fictitious discontinuity")


def generate():
    lines = ["# 三板持续运行观察", "",
             "每轮执行一次线程抢占、整数及浮点寄存器核对、队列收发、递归互斥、信号量、事件和通知检查。"
             "低优先级线程不主动让出。程序在出错时记录错误并停止提交成功轮次。"
             "测试使用周期节拍 1 kHz 的普通镜像，未配置输出引脚。", "",
             "每组记录含两个不停核采样窗口，下表列出第二个窗口最后一次完整提交。"
             "墙钟时间从烧录记录的 UTC 算起，包含连接及读取开销。work 是按 32 位回绕的低优先级工作计数。", "",
             "发现计数回退时终止上一段。后续段从首次新观测起算，段间不累计。"
             "每个采样组自身通过只代表组内取得进展。参见[中断记录及前后样本摘要](../tests/performance/results/soak-gaps.json)。"]
    for board, (model, _) in BOARDS.items():
        items = records(board)
        rows = validate(board, items, gaps(board))
        flash = items[0][1]["program"]
        lines += ["", f"## {model}", "",
                  f"启动记录 {flash['observed_utc']}，固件 ELF 摘要前缀 `{flash['elf'][:16]}`。", "",
                  "| UTC 记录 | 烧录后秒数 | 段 | 段内秒数 | tick | 成功轮次 | work |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for filename, ts, dur, segment, span, ticks, rounds, work in rows:
            lines.append(f"| [{ts}](../tests/hardware/results/{filename}) | {dur:,} | "
                         f"{segment} | {span:,} | {ticks:,} | {rounds:,} | {work:,} |")
        for before, after in zip(rows, rows[1:]):
            if before[3] != after[3]:
                lines += ["", f"**连续性中断**　{before[1]} 至 {after[1]} 之间，"
                          f"计数从 {before[5]:,} 回退至 {after[5]:,} tick。"
                          f"上一段最后一次观测距离起点 {before[4]:,} 秒。"
                          "两份记录的内部 Flash 均与同一 ELF 匹配。无法从记录确定中断原因或精确时刻。"]
    lines += ["", "## 复核方法与范围", "",
              "运行 `python tests/performance/soak_report.py --check`。复核器逐次比较程序、芯片、采样方式、"
              "故障状态、计数差值及相邻和累计的 UTC 时间。该负载在本次 M4 和 M7 配置下"
              "分别每 4 和 3 tick 提交一次，首次等待 2 tick。要求这一观测关系在各快照成立。"
              "主机计时容差为 3% 加 2 秒，组内间隔容差为 0.5 秒。"
              "脚本对每块板执行七项反例检查，对中断另测未登记、记录缺失、摘要错误和虚构回退。"
              "使用 --require-continuity 时只接受从烧录至末次观测没有中断的记录。", "",
              "同一段内的采样结果与持续运行相符。两次读取之间的每一条指令没有被连续记录，"
              "不能排除所有瞬态异常，也不能据此推导失效率、精确时钟频率或 WCET。"
              "实际复测流程见[台架说明](../tests/hardware/README.md)。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--require-continuity", action="store_true")
    args = parser.parse_args()
    if args.require_continuity:
        for board in BOARDS:
            try:
                validate(board, records(board))
            except ValueError as error:
                raise SystemExit(f"DISCONTINUITY {board} {error}") from error
    reject_mutations()
    output = ROOT / "docs/SOAK.md"
    rendered = generate()
    if args.check:
        require(output.read_text(encoding="utf-8") == rendered, "soak report needs regeneration")
    else:
        output.write_text(rendered, encoding="utf-8", newline="\n")
    print("PASS evidence checks for", sum(len(records(b)) for b in BOARDS), "observations,",
          sum(len(gaps(b)) for b in BOARDS), "discontinuity record(s),",
          sum(7 + 4 * bool(gaps(b)) for b in BOARDS), "negative cases")
