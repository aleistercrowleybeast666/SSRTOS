"""Trace the verified benchmark firmware. No physical connection or semihosting."""
import argparse
from collections import defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import threading
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
CLI = Path(os.environ.get("SSRTOS_CLI", ROOT / "target/debug/ss"))
SAMPLES = 32
DESCRIPTION = {
    "Syscall": "读取线程 ID，含 SVC 封装与返回",
    "Notify": "向本线程发送位通知并取走",
    "Semaphore": "给出后取走，无等待者",
    "Mutex": "无竞争加锁及解锁",
    "Queue": "发送并取回一个 u32",
    "State": "直连 State 发布一次，含调度检查",
    "Bus": "主题扇出到两条队列和一个 State",
    "Wake": "通知发送前至高优先级等待者返回",
    "Switch": "上述唤醒路径最后一次 PendSV 入口至等待者返回",
    "Mpu": "唤醒最后一次 PendSV 中三次 MPU 区域编码与写入",
    "Restart": "申请重启至被重启应用第一条指令",
    "TickPrologue": "SysTick 入口至 Rust 处理函数，未含硬件响应",
    "TimerWake": "睡眠到期 SysTick 入口至调用者恢复",
    "BudgetStop": "耗尽预算的 SysTick 入口至另一上下文开始",
}
FIXED = ("Syscall", "Notify", "Semaphore", "Mutex", "Queue", "State", "Bus", "Wake")


def verify(project, simulation):
    flags = ["--simulation"] if simulation else []
    data = json.loads(subprocess.check_output(
        [CLI, "verify", project, *flags, "--json"], cwd=ROOT, timeout=120))["data"]
    out = project / ".ss" / ("simulation" if simulation else "build")
    raw = (out / "firmware.elf").read_bytes()
    if data["simulation"] != simulation or hashlib.sha256(raw).hexdigest() != data["elf_sha256"]:
        raise RuntimeError("wrong or stale benchmark image")
    info = json.loads((out / "image.json").read_bytes())
    if info["elf_sha256"] != data["elf_sha256"]:
        raise RuntimeError("measurement report does not match firmware")
    return info


def symbols(elf):
    names = {}
    raw = subprocess.check_output(["arm-none-eabi-nm", "-n", elf], timeout=10)
    for line in raw.decode().splitlines():
        fields = line.split()
        if len(fields) == 3:
            names[fields[2]] = int(fields[0], 16) & ~1
    return names


def locations(out):
    elf = out / "firmware.elf"
    kernel = symbols(elf)
    apps = [symbols(out / f"app_{i}/app.elf") for i in range(4)]
    entries = ["Bench_Receive", "Bench_Run", "Responder_Run", "Observer_Run", "Limiter_Run"]
    for i, name in enumerate(entries):
        if kernel[f"__ss_entry_{i}"] != apps[max(0, i - 1)][name]:
            raise RuntimeError(f"mismatched entry for {name}")
    loc = {k: v for k, v in apps[0].items() if k.startswith("Bench_")}
    loc.update({k: kernel[k] for k in ("SysTick_Handler", "ss_arch_tick", "ss_arch_idle",
                                       "ss_arch_test_finish", "PendSV_Handler", "ss_arch_fault")})
    loc["Bench_RestartEnd"] = apps[1]["Responder_Run"]
    # This decoder is specific to the measured ARM -Os build. Refuse to guess
    # a range if the compiler inlines or duplicates the MPU programming code.
    dis = subprocess.check_output(["arm-none-eabi-objdump", "-C", "-d", "--no-show-raw-insn", elf],
                                  timeout=10, text=True)
    calls = re.findall(r"^\s*([0-9a-f]+):\s+bl\s+[0-9a-f]+ <runtime::mpu::region>$", dis, re.M)
    if len(calls) != 3:
        raise RuntimeError("cannot identify the three MPU writes")
    loc["MpuBegin"] = int(calls[0], 16)
    loc["MpuEnd"] = int(calls[2], 16) + 4
    parts = json.loads((out / "partitions.json").read_bytes())
    if [p["app"] for p in parts] != ["bench", "responder", "observer", "limiter"]:
        raise RuntimeError("different benchmark topology")
    return loc, parts


class Intervals:
    def __init__(self, loc, parts):
        self.pc = loc
        self.parts = parts
        self.start = {loc[f"Bench_{k}Begin"]: k for k in (*FIXED, "Restart", "Sleep")}
        self.end = {loc[f"Bench_{k}End"]: k for k in (*FIXED, "Restart", "Sleep")}
        self.begin = {}
        self.results = defaultdict(list)
        self.ticks = 0
        self.systick_records = []
        self.tick_count = {}
        self.interruptions = defaultdict(int)
        self.accepted = False
        self.wake_segments = []
        self.pending = []
        self.limiter = range(parts[-1]["flash"], parts[-1]["flash"] + parts[-1]["flash_bytes"])
        self.app_first = parts[-1]["flash"]
        self.app_last = parts[0]["flash"] + parts[0]["flash_bytes"]
        self.idle = range(loc["ss_arch_idle"], loc["ss_arch_idle"] + 6)
        self.watched = set(loc.values())

    def open(self, name, counter):
        self.begin[name] = counter
        self.tick_count[name] = self.ticks

    def close(self, name, counter):
        if name not in self.begin or counter <= self.begin[name]:
            raise RuntimeError(f"invalid interval for {name} at trace record {counter}")
        self.results[name].append(counter - self.begin.pop(name))
        self.interruptions[name] += int(self.ticks > self.tick_count.pop(name))

    def observe(self, pc, previous, n):
        loc = self.pc
        if "BudgetStop" in self.begin:
            if pc in self.idle or self.app_first <= pc < self.app_last:
                if pc in self.limiter:
                    raise RuntimeError("budget owner immediately resumed")
                self.close("BudgetStop", n)
        if pc not in self.watched:
            return False
        if pc in self.start:
            name = self.start[pc]
            if name in self.begin:
                raise RuntimeError(f"duplicate start {name}")
            self.open(name, n)
        elif pc in self.end:
            name = self.end[pc]
            if name == "Restart" and name not in self.begin:
                return False  # initial boot
            if name == "Sleep":
                self.begin.pop("Sleep")
                self.tick_count.pop("Sleep")
                self.close("TimerWake", n)
            else:
                if name == "Wake":
                    if not self.pending or "mpu_end" not in self.pending[-1] or "Mpu" in self.begin:
                        raise RuntimeError("wake ended without a complete MPU span")
                    # Switch measures the last PendSV. Attribute its MPU span
                    # to that dispatch and preserve every earlier span as well.
                    final = self.pending[-1]
                    if not (self.begin["Wake"] < final["pendsv"] == self.begin["Switch"] < final["mpu_begin"]
                            < final["mpu_end"] < n):
                        raise RuntimeError("invalid final wake interval order")
                    self.wake_segments.append({"start": self.begin["Wake"], "end": n, "segments": self.pending})
                    self.results["Mpu"].append(final["mpu_end"] - final["mpu_begin"])
                    self.interruptions["Mpu"] += int(final["mpu_end_tick"] > final["mpu_begin_tick"])
                    self.pending = []
                    self.close("Switch", n)
                self.close(name, n)
        elif pc == loc["SysTick_Handler"]:
            if "TickPrologue" in self.begin:
                raise RuntimeError("incomplete SysTick prologue")
            self.ticks += 1
            self.systick_records.append(n)
            self.open("TickPrologue", n)
            if "Sleep" in self.begin:
                self.open("TimerWake", n)
            if len(self.results["TimerWake"]) == SAMPLES and previous in self.limiter:
                self.open("BudgetStop", n)
        elif pc == loc["ss_arch_tick"]:
            self.close("TickPrologue", n)
        elif pc == loc["PendSV_Handler"] and "Wake" in self.begin:
            if self.pending:
                prior = self.pending[-1]
                if "mpu_end" not in prior or n <= prior["mpu_end"] or self.ticks <= prior["tick"]:
                    raise RuntimeError("duplicate PendSV without a complete prior span and intervening tick")
            elif n <= self.begin["Wake"]:
                raise RuntimeError("invalid PendSV position")
            self.open("Switch", n)
            self.pending.append({"pendsv": n, "tick": self.ticks})
        elif pc == loc["MpuBegin"] and "Switch" in self.begin:
            if "mpu_end" in self.pending[-1] or "Mpu" in self.begin or n <= self.begin["Switch"]:
                raise RuntimeError("duplicate MPU programming in one PendSV")
            self.open("Mpu", n)
        elif pc == loc["MpuEnd"] and "Switch" in self.begin:
            if "Mpu" not in self.begin or n <= self.begin["Mpu"]:
                raise RuntimeError("unmatched MPU end")
            self.pending[-1].update(mpu_begin=self.begin.pop("Mpu"), mpu_begin_tick=self.tick_count.pop("Mpu"),
                                    mpu_end=n, mpu_end_tick=self.ticks)
        elif pc == loc["Bench_Accept"]:
            self.accepted = True
        elif pc == loc["ss_arch_fault"]:
            raise RuntimeError("unexpected CPU exception in benchmark")
        elif pc == loc["ss_arch_test_finish"]:
            if not self.accepted:
                raise RuntimeError("benchmark assertion failed")
            return True
        return False

    def finish(self):
        counts = {k: len(self.results[k]) for k in DESCRIPTION}
        if not self.accepted or self.begin:
            raise RuntimeError(f"no successful terminal or open intervals {self.begin}")
        for name, count in counts.items():
            if count < SAMPLES or (name not in ("TickPrologue", "BudgetStop") and count != SAMPLES):
                raise RuntimeError(f"incomplete trace {counts}")
        if self.pending or len(self.wake_segments) != SAMPLES:
            raise RuntimeError("incomplete wake history")
        return {k: self.results[k] for k in DESCRIPTION}


def records(path, process):
    # Writing each trace to a pipe is prohibitively expensive on Windows.
    # Keep the regular file on the caller's temp volume, read bounded chunks
    # and discard it once success or a validation error has been observed.
    partial = b""
    while not path.exists():
        if process.poll() is not None:
            raise RuntimeError("QEMU could not open the trace")
        time.sleep(.01)
    with path.open("rb") as stream:
        while True:
            buf = stream.read(512 * 1024)
            if not buf:
                if process.poll() is not None:
                    break
                time.sleep(.01)
                continue
            lines = (partial + buf).split(b"\n")
            partial = lines.pop()
            if len(partial) > 32768:
                raise RuntimeError("unexpected trace format")
            yield from lines


def trace(out, shift):
    loc, parts = locations(out)
    intervals = Intervals(loc, parts)
    flags = ["-M", "netduinoplus2", "-nographic", "-serial", "none", "-monitor", "none",
             "-no-reboot", "-accel", "tcg,one-insn-per-tb=on", "-icount",
             f"shift={shift},align=off,sleep=off", "-d", "exec,nochain", "-kernel", "firmware.elf"]
    with tempfile.TemporaryDirectory(prefix="ss profile ") as tmp:
        return collect(out, Path(tmp) / "tcg.log", intervals, flags, loc)


def collect(out, path, intervals, flags, loc):
    process = subprocess.Popen(["qemu-system-arm", *flags, "-D", path], cwd=out, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, bufsize=256 * 1024)
    timer = threading.Timer(180, process.kill)
    timer.start()
    previous = n = 0
    other = []
    try:
        for line in records(path, process):
            if not line.startswith(b"Trace "):
                if len(other) < 4:
                    other.append(line[:256].decode(errors="replace"))
                continue
            pc = int(line.split(b"/", 2)[1], 16)
            n += 1
            if n % 250000 == 0:
                print(f"trace: {n} records, tick {intervals.ticks}, pc={pc:#x}", flush=True)
            if n > 15_000_000:
                raise RuntimeError("trace record limit")
            if intervals.observe(pc, previous, n):
                break
            previous = pc
        else:
            raise RuntimeError(f"QEMU ended before the success marker at {n}, {other}")
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        process.stderr.close()
    values = intervals.finish()
    return {"raw": values, "wake_segments": intervals.wake_segments, "with_systick": dict(intervals.interruptions),
            "records": n, "systick_records": intervals.systick_records, "trace_flags": flags, "addresses": loc}


def summarize(values):
    ordered = sorted(values)
    return {"count": len(values), "min": ordered[0], "median": statistics.median(ordered),
            "p95": ordered[math.ceil(len(ordered) * .95) - 1], "max": ordered[-1]}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", type=Path, default=ROOT / "examples/benchmark")
    ap.add_argument("--output", type=Path, default=ROOT / "target/acceptance")
    ap.add_argument("--shift", type=int, choices=(2, 3), default=3)
    ap.add_argument("--repeat", type=int, choices=range(1, 11), default=2)
    args = ap.parse_args()
    norm = verify(args.project, False)
    sim = verify(args.project, True)
    runs = []
    for _ in range(args.repeat):
        result = trace(args.project / ".ss/simulation", args.shift)
        print(f"trace {len(runs)+1}: {result['records']} records", flush=True)
        runs.append(result)
    if sim != verify(args.project, True) or norm != verify(args.project, False):
        raise RuntimeError("source or image changed while tracing")
    identical = all(runs[0]["raw"] == r["raw"] for r in runs) if len(runs) > 1 else None
    version = subprocess.check_output(["qemu-system-arm", "--version"]).decode().splitlines()[0]
    summary = {k: summarize([x for r in runs for x in r["raw"][k]]) for k in DESCRIPTION}
    report = {"unit": "TCG one-instruction translation-block trace records", "hardware": None,
              "wcet": None, "proven_stop_bound": None, "emulator": version,
              "ordinary": norm, "simulation": sim, "identical_samples": identical,
              "summary": summary, "descriptions": DESCRIPTION, "runs": runs}
    rows = ["# SSRTOS · Cortex-M4F 仿真路径开销", "",
            f"{version}，netduinoplus2，icount shift={args.shift}，{args.repeat} 轮。",
            ("单轮运行，未比较各轮一致性。" if identical is None else
             f"各轮原始样本完全相同 · {'是' if identical else '否'}。"),
            "计量单位为每块至多一条目标指令的 TCG 跟踪记录。区间含起点，不含终点。"
            "记录数可能包括异常重试和条件执行，不等于实板周期、实际耗时或 WCET。", "",
            "| 路径 | 样本 | 最小 | 中位 | P95 | 最大 | 含额外 SysTick |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for key, stat in summary.items():
        interrupts = sum(r["with_systick"].get(key, 0) for r in runs)
        rows.append(f"| {DESCRIPTION[key]} | {stat['count']} | {stat['min']} | {stat['median']:g} "
                    f"| {stat['p95']} | {stat['max']} | {interrupts} |")
    dispatches = sum(len(wake["segments"]) for r in runs for wake in r["wake_segments"])
    rows += ["", f"共 {summary['Wake']['count']} 次唤醒，区间内共 {dispatches} 次 PendSV。"
             "唤醒耗时包含期间全部调度和打断。Switch 和 Mpu 每轮只取最后一次 PendSV 及其中的 MPU 区间。"
             "各段记录位置与 SysTick 序号见 JSON 的 runs[].wake_segments 和 runs[].systick_records。",
             "", "## 镜像和边界", "",
             "| 镜像 | 已编程 Flash | 含填充 BIN | 预留 RAM | ELF SHA-256 |",
             "| --- | ---: | ---: | ---: | --- |"]
    for label, image in [("普通", norm), ("仿真", sim)]:
        rows.append(f"| {label} | {image['flash']['programmed_bytes']} B | "
                    f"{image['flash']['raw_bin_bytes']} B | {image['ram']['loaded_or_reserved']} B | "
                    f"`{image['elf_sha256']}` |")
    rows += ["", "完整原始样本、跟踪参数、符号地址与布局见 [benchmark.json](benchmark.json)。"
             "分位采用向上取整的顺位。不同路径可相互包含，不能相加。"
             "中断引脚到向量入口、异常硬件自动压栈、流水线、总线争用、物理超限停止延迟以及 WCET 均未测定或证明。", ""]
    args.output.mkdir(exist_ok=True, parents=True)
    (args.output / "benchmark.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.output / "benchmark.md").write_text("\n".join(rows), encoding="utf-8")
    print(f"PASS {len(summary)} benchmark paths, repeats identical = {identical}", flush=True)


if __name__ == "__main__":
    main()
