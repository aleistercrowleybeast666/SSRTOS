"""Cross-check the archived per-port scheduler trace and current sources."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT/"tests/performance/results/architecture-traces.json"
DOC = ROOT/"docs/SCHEDULER_TRACES.md"

# CPU, QEMU board, CPU implemented by QEMU, interrupt number,
# timer input in Hz, exercise FP register preservation.
TARGETS = {
    "cortex-m4": ("netduinoplus2", "cortex-m4", 15, 168000000, True),
    "cortex-m7": ("mps2-an500", "cortex-m7", 15, 25000000, True),
    "cortex-m0": ("microbit", "cortex-m0", 15, 16000000, False),
    "cortex-m0plus": ("microbit", "cortex-m0", 15, 16000000, False),
    "cortex-m3": ("netduino2", "cortex-m3", 15, 120000000, False),
    "cortex-m1": ("microbit", "cortex-m0", 15, 16000000, False),
    "cortex-m23": ("mps2-an505", "cortex-m33", 15, 20000000, False),
    "cortex-m33": ("mps2-an505", "cortex-m33", 15, 20000000, True),
    "cortex-m35p": ("mps2-an505", "cortex-m33", 15, 20000000, True),
    "cortex-m52": ("mps3-an547", "cortex-m55", 15, 32000000, True),
    "cortex-m55": ("mps3-an547", "cortex-m55", 15, 32000000, True),
    "cortex-m85": ("mps3-an547", "cortex-m55", 15, 32000000, True),
    "cortex-r5": ("realview-eb", "cortex-r5", 36, 1000000, False),
    "cortex-r52": ("mps3-an536", "cortex-r52", 30, 62500000, False),
    "rv32": ("virt", "rv32", 7, 10000000, False),
    "rv64": ("virt", "rv64", 7, 10000000, False),
}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify(data):
    assert data["scope"] == "QEMU_SCHEDULER_TRACE_ONLY"
    c = data["contract"]
    assert c["source"] == sha(ROOT/"proof/SSPartition.lean")
    assert c["frame_source"] == sha(ROOT/"proof/SSFrame.lean")
    assert c["theorems"] == 25 and c["frame_hex"] == "00142903020202ca"
    assert c["lean"].startswith("Lean (version 4.19.0,")
    root_sources = ["arch/riscv/trap.S","arch/arm/entry.S","arch/arm/entry_v6m.S","arch/arm/frame.rs"]
    primary = ["tests/architecture/"+s for s in [
        "run.py","targets_m.py","probe.rs","arm_m.ld","arm_m.rs","worker_m.S",
        "model.ld","arm_r.rs","arm_r.S","rvboot.S","riscv.rs"]]
    for folder in ("core/src","kernel/src"):
        primary.extend(p.relative_to(ROOT).as_posix() for p in (ROOT/folder).rglob("*.rs"))
    assert data["sources"] == {name:sha(ROOT/name) for name in primary+root_sources}
    records = {r["cpu"]:r for r in data["targets"]}
    assert records.keys() == TARGETS.keys() and len(data["targets"]) == len(TARGETS)
    trace = bytes.fromhex(c["frame_hex"]) * 128
    for name, (board, cpu, irq, freq, fp) in TARGETS.items():
        row = records[name]
        assert row["model"] == board and row["irq"] == irq
        assert row["tick_hz"] == 500 and row["counts_per_tick"] * 500 == freq
        assert row["ticks"] == 1024 and row["final_tick"] == 512
        assert row["frame_repetitions"] == 128 and row["switches"] == 512
        assert row["charges"] == [256,128,512,128] and row["expected_deadline_events"] == 384
        assert row["trace_sha256"] == hashlib.sha256(trace).hexdigest()
        assert re.fullmatch("[0-9a-f]{64}",row["elf_sha256"])
        assert row["hardware_verified"] is False and row["context_error_rejected"] is True
        if name.startswith("cortex-m"):
            assert row["model_cpu"] == cpu and row["proxy"] is (cpu != name)
            assert row["clock_hz"] == freq and row["exception_padding"] == [0,4]
            assert row["production_assembly"] and row["production_frame_checks"] and row["guard_bytes"] == 32
            assert row["integer_and_fp_markers"] is fp and row["fp_error_rejected"] is fp
            entry = "entry_v6m.S" if name in ("cortex-m0","cortex-m0plus","cortex-m1","cortex-m23") else "entry.S"
            assert row["entry_sha256"] == data["sources"]["arch/arm/"+entry]
            assert row["frame_sha256"] == data["sources"]["arch/arm/frame.rs"]
    return records


def summarize(data):
    records = verify(data)
    versions = sorted({v["qemu"] for v in records.values()})
    out = ["# 处理器定时中断与调度轨迹","",
           "每种配置运行 128 个主帧。8 个节拍的事件字节依次为 `00 14 29 03 02 02 02 ca`。"
           "对照源是 [Lean 调度模型](../proof/SSPartition.lean)，中断路径调用实际的 CoreState 和 Schedule。"
           "测试前另行检查[异常现场模型](../proof/SSFrame.lean)，合计 25 条定理。","",
           "每种配置都执行 1,024 个节拍、512 次运行者切换和一次 32 位软件时钟回绕。"
           "三个始终就绪且故意不完成作业的线程共报告 384 个预期时限事件。"
           "三个线程和空闲路径依次占用 256、128、512、128 个节拍。"
           "运行中每次都核对选择、预算、时限和工作计数。执行结束后逐字节比对完整轨迹。","",
           "|目标|仿真板|仿真 CPU|中断号|每节拍计数|现场检查|",
           "|---|---|---|---:|---:|---|"]
    for name, (board, cpu, irq, _, fp) in TARGETS.items():
        kind = "整数与标量浮点" if fp else "整数"
        if name.startswith("cortex-m"):
            kind += "，两种对齐"
        label = cpu + (" 代理" if name != cpu else "")
        out.append(f"|{name}|{board}|{label}|{irq}|{records[name]['counts_per_tick']:,}|{kind}|")
    out += [""," · ".join(versions)+"。时钟使用仿真机型给出的定时器输入值，频率为 500 Hz。"
            "表中 M 系列的中断号是异常号 15，R 系列是 GIC 中断号，RISC-V 是机器定时器中断原因号。"
            "每个配置还运行一个错误的整数现场样本。表中有浮点检查的配置另运行一个错误的 S31 样本。"
            "错误现场须在恢复前被识别。","",
            "每个 Cortex-M 测试链接 SDK 的复位入口、SVC、SysTick、PendSV 和帧范围检查。"
            "调度回调及工作线程由测试程序提供。各线程均不主动让出，空闲路径也用计数循环观测。"
            "该结果不能推断所有生产路径正确，也不能用于实板延迟估计或 WCET。"
            "指令集代理不等同于该型号的硬件实现。","",
            "[原始记录与源码摘要](../tests/performance/results/architecture-traces.json) · "
            "[复现与时钟来源](../tests/architecture/README.md) · [实时性假设](ARCHITECTURE_TIMING.md)",""]
    return "\n".join(out)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check",action="store_true")
    args = p.parse_args()
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    data = json.loads(SOURCE.read_bytes())
    text = summarize(data)
    for k,v in [("trace_sha256","0"*64),("hardware_verified",True),("fp_error_rejected",False),
                ("model_cpu","cortex-m0"),("exception_padding",[0]),("final_tick",0),
                ("expected_deadline_events",0),("counts_per_tick",1234)]:
        variant = deepcopy(data)
        next(r for r in variant["targets"] if r["cpu"]=="cortex-m7")[k] = v
        try:
            verify(variant)
        except AssertionError:
            continue
        raise AssertionError("accepted changed "+k)
    if args.check:
        if DOC.read_text(encoding="utf-8")!=text:
            raise SystemExit("Regenerate docs/SCHEDULER_TRACES.md")
    else:
        DOC.write_text(text,encoding="utf-8",newline="\n")
    print("PASS 16 scheduler traces, source correspondence and 8 negative controls")
