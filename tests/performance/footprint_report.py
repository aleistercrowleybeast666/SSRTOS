"""Compare checked ELF records for the original and compact Standard kernels."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "tests/performance/results"
OUT = ROOT / "docs/FOOTPRINT.md"


def compare():
    base = json.loads((DIR/"size-before.json").read_bytes())
    current = json.loads((DIR/"size.json").read_bytes())
    before = base["results"]
    if not set(before) <= set(current) or len(before) != 37:
        raise ValueError("missing cost baseline")
    for name, data in current.items():
        if (data["flash"] + data["inside"] != data["elf_load"]
                or data["elf_load"] + data["gaps"] != data["bin"]
                or data["inside"] + data["gaps"] != data["padding"]
                or min(data["inside"], data["gaps"]) < 0):
            raise ValueError("inconsistent Flash layout for " + name)
    rows = []
    for key in ["Minimal407", "Minimal103", "One", "TwoThreads", "Notify", "Queue8",
                "Work4", "Log", "Shell", "MPU", "Lifecycle"]:
        old, new = before[key], current[key]
        if old["thread_stacks"] != new["thread_stacks"] or old["idle"] != new["idle"]:
            raise ValueError("stack sizes changed")
        if key.startswith("Minimal"):
            ordinary = current[key.replace("Minimal", "Regular")]
            if (new["ram"]-new["thread_stacks"] > 2048 or new["msp"] != 1536
                    or ordinary["msp"] != 4096 or new["flash"] > 3072
                    or ordinary["ram"] - new["ram"] != 2560):
                raise ValueError("unexpected compact profile")
        elif old["system_sha256"] != new["system_sha256"]:
            raise ValueError("configuration changed for " + key)
        diff = new["flash"]-old["flash"]
        rows.append(f'|{key}|{old["flash"]:,} → {new["flash"]:,}|{diff:+,} ({diff/old["flash"]:+.1%})'
                    f'|{old["ram"]:,} → {new["ram"]:,}|{new["msp"]:,}|{new["thread_stacks"]:,}'
                    f'|{old["runtime"]:,} → {new["layout"]["runtime"]:,}|')
    ac = current["Minimal407"]
    left = ac["ram"] - ac["msp"] - ac["thread_stacks"] - ac["idle"] - ac["layout"]["runtime"]
    if left < 0:
        raise ValueError("overlapping RAM categories")
    return f"""# 内核与服务占用

下表比较[改动前 {base["kernel_revision"]}](../tests/performance/results/size-before.json)和[本次独立检查的 ELF](../tests/performance/results/size.json)。Flash 列按 HEX 数据记录求和，RAM 列统计已分配或预留空间。每个工程另从 ELF 装载段和 BIN 交叉核对字节及地址。ELF 装载长度含段内填充，BIN 另含段间空洞。三项均不包含芯片的擦除与写入粒度。Runtime 是编译器给出的运行时结构体大小，已经包含在 RAM 中。应用栈、Idle 栈和 MSP 分开计算。Flash 含向量表、应用及启动代码。

|工程|Flash B|Flash 变化|总 RAM B|现 MSP B|应用栈 B|Runtime B|
|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(rows)}

## 如何选择

- `minimal` 和 `f103` 使用 `kernel.compact_stack = true`。自动恢复常规栈时可在报告的 `image.ram.compact_stack_active` 中确认。保持相同应用并关闭该选项后，F407 为 {current["Regular407"]["flash"]:,} B Flash，F103 为 {current["Regular103"]["flash"]:,} B，两者均为 {current["Regular407"]["ram"]:,} B RAM。
- 两个精简模板都保留 768 B 应用栈和 256 B Idle 栈。F407 的 {ac["ram"]:,} B 包含 {ac["layout"]["runtime"]} B Runtime、1,536 B 异常栈、上述两份栈及 {left} B 其他分配和对齐。扣除应用栈还剩 {ac["ram"]-ac["thread_stacks"]:,} B。RAM 降幅主要来自缩小异常栈预留。
- 单线程基准 One 使用 2,048 B 应用栈和 4 KiB 异常栈。该组配置不改变栈容量，便于单看代码、通知和等待对象的变化。带 MPU 或应用恢复的工程保留可重复初始化上下文的路径，部分工程的 Flash 略增。
- 本次检查了 {len(current)} 份配置，包括按需启用的工作队列、日志、看门狗、参数、Shell、追踪和只读文件。完整对照及逐项增量见[模块体积矩阵](../tests/performance/results/size.md)。不同基准的增量不能直接求和。

## 复算和范围

```powershell
python tests/performance/size_matrix.py --jobs 2 --output tests/performance/results
python tests/performance/footprint_report.py --check
python tests/host/compact_profiles.py
```

F407 及 G474 另有[实板延迟与栈标记记录](LATENCY.md)。栈水位受任务、异常嵌套和编译选项影响。应用增加功能后应查看新报告，不能把此处的测量值当成最坏栈深度。F103 已交叉编译并在 CPU 代理机启动，尚未测量实板。
"""


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--check", action="store_true")
    report = compare()
    if args.parse_args().check:
        if OUT.read_text(encoding="utf-8") != report:
            raise SystemExit("stale footprint comparison")
    else:
        OUT.write_text(report, encoding="utf-8", newline="\n")
    print("PASS compact stack and comparable feature size baselines")
