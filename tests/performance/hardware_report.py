"""Check raw DWT series, nominal memory constraints and produce a comparison."""
from pathlib import Path
import argparse
import hashlib
import json
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
HARDWARE = ROOT / "tests/hardware"
sys.path.insert(0, str(HARDWARE))
import samples

BOARDS = {"f407ve": ("STM32F407VET6", 16), "g474rc": ("STM32G474RCT6", 16),
          "h743zi": ("STM32H743ZIT6", 64)}


def validated(board, model, mhz):
    report = json.loads((HARDWARE / "results" / f"{board}-benchmark-cycles.json").read_bytes())
    data, flash = report["observation"], report["program"]
    for key in ["elf", "model", "board", "idcode", "cpuid", "flash_kib_observed"]:
        if data[key] != flash[key]:
            raise ValueError(f"{board} mismatched {key}")
    if not (report["hardware"] and flash["verified"] and data["matched_elf"]
            and flash["model"] == model and data["result"] == "PASS" and data["benchmark_completed"]
            and not data["cfsr"] and data["hsi_field"] and data["systick_load"] == mhz * 1000 - 1
            and data["clock_hz_configured"] == mhz * 1000000 and data["wcet"] is None):
        raise ValueError(f"{board} incomplete evidence")
    raw = struct.pack("<4s5I", b"SSC1", 1, 1, mhz * 1000000, len(samples.METRICS), samples.CAPACITY)
    for name in samples.METRICS:
        values = data["metrics"][name]["cycles"]
        raw += struct.pack("<33I", len(values), *values)
    if hashlib.sha256(raw).hexdigest() != data["sha256"]:
        raise ValueError(f"{board} trace digest mismatch")
    for k, v in samples.decode(raw, mhz * 1000000).items():
        if data[k] != v:
            raise ValueError(f"{board} inconsistent {k}")
    return data


def render():
    rows = {b: validated(b, *profile) for b, profile in BOARDS.items()}
    lines = [
        "# 实板周期采样", "",
        "三块 MCU 均执行相同负载，Standard、MPU、周期节拍 1 kHz、优化 s、关闭 LTO 和数据缓存。"
        "固件布局限制在内部 Flash 前 128 KiB。使用 SSRTOS 的四应用、五线程[基准工程](../examples/benchmark/README.md)。",
        "",
        "数值为 32 个原始样本的最小值 / 中位数 / 最大值，单位为 CPU 周期。各列括号内为 HSI 配置频率，"
        "未校准晶振或实测时钟频率。SysTick 相位由重装寄存器和当前值求出，其余项来自 DWT CYCCNT。",
        "",
        "| 内核区间 | " + " | ".join(f"{m} ({hz} MHz)" for m, hz in BOARDS.values()) + " |",
        "|---|---:|---:|---:|",
    ]
    for name in samples.METRICS:
        line = [f"`{name}`"]
        for data in rows.values():
            row = data["metrics"][name]
            line.append(" / ".join(f"{row[k]:g}" for k in ["min", "median", "max"]))
        lines.append("| " + " | ".join(line) + " |")
    lines += ["", "## 边界", "",
              "计数区间有重叠。switch 包含可选的恢复处理，MPU 和调度选择区间在其内部。wake 与 restart 记录立即交接命中时的调度选择。"
              "预算停止只计从消耗最后一个 tick 的 Rust 处理入口到选择另一上下文。中断进入前的延迟、完整寄存器恢复和对外输出均未覆盖。"
              "观测最大值不能作为 WCET 或物理停止上界。不同主频、流水线、Flash 访问和缓存设置会影响结果。",
              "", "## 经校验的样本", "",
              "采集时核对实板内部 Flash 各装载段、应用成功标记、芯片身份、系统时钟选择、SysTick 和异常状态。"
              "报告脚本会重建 SSC1 二进制记录并重新计算 SHA-256 和统计值。", ""]
    for b, row in rows.items():
        lines.append(f"- [{row['model']} 原始记录](../tests/hardware/results/{b}-benchmark-cycles.json)，"
                     f"{row['observed_utc']}，ELF `{row['elf'][:16]}`。")
    lines += ["", "运行 `python tests/performance/hardware_report.py --check` 可离线校验现有结果。"
              "实板复测方法见[台架说明](../tests/hardware/README.md)。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / "docs/PERFORMANCE_HARDWARE.md"
    content = render()
    if args.check:
        if content != path.read_text(encoding="utf-8"):
            raise SystemExit("DWT report differs from observations")
    else:
        path.write_text(content, encoding="utf-8", newline="\n")
    print("PASS DWT series and measurement boundaries, 3 x 14 x 32 samples")
