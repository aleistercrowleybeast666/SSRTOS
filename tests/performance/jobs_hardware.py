"""Replay SSJ1 files and compare each measured application to the SSJob bytes."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import re
import argparse
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs/JOB_MEASUREMENTS.md"
STUDIO = ROOT / "tools/studio/src/job-samples.ts"
sys.path.insert(0, str(ROOT / "tests/hardware"))
import job_trace
from job_report import BOARDS, ENTRIES, REPORT, match_record, require


def verified(board, item, record):
    program, obs = record["program"], record["observation"]
    model, hz = BOARDS[board]
    require(record["hardware"] and program["verified"] and not program["verified_protected"]
            and program["rdp"] == "aa" and not program["write_protection"]
            and program["status"] == "STANDARD" and program["lean_theorems"] > 0,
            "unverified instrumented executable")
    for k in ("model", "board", "elf", "idcode", "cpuid", "flash_kib_observed"):
        require(program[k] == obs[k], "unexpected board or mixed records")
    # For these specific images .ss_abi is aligned to 32 and .text
    # starts four bytes beyond .ss_tables. LOAD file lengths include both gaps.
    vectors = {"f407ve": 392, "g474rc": 472, "h743zi": 664}[board]
    alignment = -vectors % 32 + 4
    require(program["board"] == model + "@SWD-HSI" and re.fullmatch("[0-9a-f]{64}", obs["elf"])
            and obs["vtor"] == "0x8000000" and program["observed_utc"].endswith("Z")
            and obs["observed_utc"].endswith("Z")
            and datetime.fromisoformat(program["observed_utc"]) < datetime.fromisoformat(obs["observed_utc"])
            and obs["flash_programmed"] + alignment == sum(n for _, n in program["segments"])
            and 0 < obs["trace_reserved"] < obs["ram_reserved"] <= 512 * 1024, "invalid evidence metadata")
    raw = bytes.fromhex(item["little_endian_hex"])
    require(program["model"] == model == item["model"] and obs["elf"] != item["firmware_elf"]
            and obs["application_sha256"] == item["code_sha256"] == hashlib.sha256(raw).hexdigest()
            and obs["trace_reserved"] == job_trace.LENGTH + 88 and obs["matched_elf"]
            and obs["hsi_field"] and obs["halted_for_sampling"] and obs["cfsr"] == 0
            and obs["systick_load"] == hz // 500 - 1 and not obs["frequency_measured"],
            "application bytes, clock or trace details differ")
    data = job_trace.replay(obs, hz)
    require([g["thread"] for g in data["grouped"]] == [0, 1]
            and all(g["jobs"] == 32 for g in data["grouped"]), "incomplete workload")
    return data["grouped"]


def negatives(board, item, record):
    for section, changes in (
        ("program", {"verified": False, "model": "", "lean_theorems": 0, "rdp": "00",
                     "verified_protected": True, "observed_utc": record["observation"]["observed_utc"]}),
        ("observation", {"vtor": "0x8008000", "cfsr": 1, "matched_elf": False, "application_sha256": "0" * 64,
                         "trace_reserved": 0, "flash_programmed": 0, "frequency_measured": True,
                         "systick_load": 0, "rows_hex": [], "physical_wcet_proven": True,
                         "elf": item["firmware_elf"], "raw_sha256": "f" * 64}),
    ):
        for key, value in changes.items():
            bad = deepcopy(record)
            bad[section][key] = value
            try:
                verified(board, item, bad)
            except ValueError:
                continue
            raise AssertionError(f"accepted incorrect {section}.{key}")


def render(archive):
    rows, services, footprints, studio = [], [], [], []
    for board, (model, hz) in BOARDS.items():
        item = archive["captures"][board]
        match_record(board, item)
        path = ROOT / "tests/hardware/results" / f"{board}-jobs-cycles.json"
        record = json.loads(path.read_bytes())
        groups = verified(board, item, record)
        negatives(board, item, record)
        observation = record["observation"]
        # Integer scaling gives the same half-up rounding as the UI for the HSI rates.
        def us(cycles):
            milli = (cycles * 1_000_000_000 + hz // 2) // hz
            return f"{milli // 1000:,}.{milli % 1000:03d}"
        studio.append(dict(model=model, mhz=hz // 1_000_000,
                           at=observation["observed_utc"], app=observation["application_sha256"],
                           jobs=[dict(entry=name, n=g["jobs"], maximum=g["elapsed_cycles"]["maximum"],
                                      first=g["first_elapsed"], later=g["later_elapsed"]["maximum"],
                                      crossed=g["crossed_tick"], redispatched=g["redispatched"])
                                 for name, g in zip(ENTRIES, groups)]))
        for entry, data in zip(ENTRIES, groups):
            elapsed = data["elapsed_cycles"]
            rows.append(f'| {model} | `{entry}` | {data["first_elapsed"]:,} | '
                        f'{data["later_elapsed"]["maximum"]:,} | {elapsed["maximum"]:,} | '
                        f'{us(elapsed["maximum"])} | {data["crossed_tick"]} / {data["redispatched"]} |')
            services.append(f'| {model} | `{entry}` | {data["to_completion_entry"]["maximum"]:,} | '
                            f'{data["completion_body"]["maximum"]:,} | {data["syscall_bodies"]["maximum"]:,} | '
                            f'{data["largest_syscall_body"]["maximum"]:,} |')
        footprints.append(f'| [{model}](../tests/hardware/results/{path.name}) | {hz//1_000_000} MHz | '
                          f'{observation["flash_programmed"]:,} / {sum(n for _, n in record["program"]["segments"]):,} | {observation["ram_reserved"]:,} | '
                          f'`{observation["application_sha256"][:16]}` |')
    ts = ("// Generated by tests/performance/jobs_hardware.py from replayed SSJ1 captures.\n"
          "export const jobSamples = " + json.dumps(studio, indent=2) + " as const\n")
    return ts, """# 双任务样例实板周期

同一份[双任务程序](../examples/realtime/control.c)分别在三块板上运行。系统节拍为 500 Hz，两个任务都每 40 个节拍释放一次，即每 80 ms 一次（12.5 Hz）。每块记录 32 次采样任务和 32 次控制任务。每个线程从首次分派到完成服务主体结束为一个区间。期间可能包括调度、中断、其他线程和采样本身。对照 [SSJ1 计时范围](JOB_TRACE.md) 和 [Lean 指令路径](JOB_PATHS.md) 阅读。

| 芯片 | 线程 | 首次周期 | 后 31 次最大周期 | 全部最大周期 | 最大值按标称频率换算 / µs | 跨节拍 / 再次分派的样本数 |
|---|---|---:|---:|---:|---:|---:|
""" + "\n".join(rows) + """

每一行都是这个采集窗口内的实测值。没有测量时钟误差，也没有穷举缓存状态、异常相位或所有任务输入。不能把这些最大值用作已证明的 WCET。配置中的 3 和 6 tick 是声明值。系统停止延迟另见[时间契约](REALTIME_TARGETS.md)。

## 服务区间

各列独立取最大值，单位均为 DWT 周期。到完成服务开始的区间已包含先前的 SVC。服务主体只统计内核处理函数附近的代码，缺少异常进入和退出等开销。不能把各列相加或用其中一列替换调用成本上界。

| 芯片 | 线程 | 到完成服务开始 | 完成服务主体 | 一次任务所有服务主体累计 | 单次服务主体 |
|---|---|---:|---:|---:|---:|
""" + "\n".join(services) + """

## 证据绑定

归档包含完整的 64 行小端记录、两次 ELF 校验对应的目标信息和采样内核的应用摘要。普通镜像和采样镜像的内核字节不同。两份镜像中的应用段摘要一致，均对应指令路径分析的应用字节。每个采样镜像额外预留 2,936 B 内核 RAM。Flash 列依次是有效节内容和 SWD 对照的 ELF 加载段文件字节。后者包含向量表后及正文前的段内对齐填充，F407 多 28 B，G474 和 H743 多 12 B。RAM 列为静态预留。

| 记录 | 标称 HSI | Flash / B | RAM / B | 应用摘要前缀 |
|---|---|---:|---:|---|
""" + "\n".join(footprints) + """

```powershell
python tests/performance/job_report.py --check --records
python tests/performance/jobs_hardware.py --check
```
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    archive = json.loads(REPORT.read_bytes())
    ts, doc = render(archive)
    for path, text in ((STUDIO, ts), (DOC, doc)):
        if args.check:
            require(path.read_text(encoding="utf-8") == text, f"{path.name} is stale")
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
    print("PASS 3 ordinary and 3 instrumented images, same application bytes, 192 measured jobs, 54 negatives")


if __name__ == "__main__":
    main()
