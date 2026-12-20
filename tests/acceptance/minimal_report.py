"""Render the two Standard heartbeat intervals and the subsequent Protected observation."""
import minimal_bench as heartbeat
from boards_report import BOARDS, md_table
from replay import read


def render(data):
    verified = heartbeat.review(data)
    fixed = read(heartbeat.INPUTS)
    samples, images, recovery, times = [], [], [], []
    for key, (short, model, _, _, _) in BOARDS.items():
        ref = fixed["boards"][key]
        obj = data["boards"][key]
        item = verified[key]
        a, b, c, d = item["heartbeat"]
        samples.append([f"[{model}]({short}.md)", f"{a} → {b}", f"{c} → {d}",
                        obj["minimal"]["cpu"]["systick_load"], "PASS"])
        images.append([short, f"`0x{ref['address']:08x}`", f"`{ref['elf'][:16]}`", f"{ref['flash']:,}",
                       f"{ref['ram']:,}", len(ref["segments"])])
        start, last = item["before"]
        new_start, new_last = item["restored"]
        recovery.append([short, f"{start:,} → {last:,}", f"{new_start} → {new_last}",
                         f"`{obj['restored']['program']['elf'][:16]}`", "PASS"])
        times.append([short, *[obj[stage]["utc"] for stage in ("before", "minimal", "again", "restored")]])
    return "\n\n".join([
        "# 最小 Standard 工程实板验证与 Protected 恢复",
        "[验收导航](README.md) · [Windows 工程包](../WINDOWS.md) · [操作步骤](../BENCH_RUNS.md) · "
        "[制品标识](../../tests/acceptance/validation/minimal_inputs.json) · [四个阶段的原始数值](../../tests/acceptance/validation/minimal.json)",
        "随包 15 个工程均有对应的目标实板观察。三个 `minimal` 是本页新增的工况，"
        "三个 `pipeline` 见[单独报告](PIPELINE.md)，另九个属于原有 104 个基线工况。"
        "每个工程只支持相应观察的结论，未把后续写回或多次读数重复计入基线。",
        "## 运行时心跳",
        "`minimal` 只有一个 [C 线程](../../examples/minimal/blink.c)，不配置外部引脚。"
        "线程先增加内存计数器，再休眠 500 个节拍。节拍 1 kHz，使用内部时钟。"
        "每轮短暂停核读取两份相同的非零数值，恢复运行，主机请求间隔 1,650 ms 后以相同方式复读。"
        "每轮要求计数增加 2 至 6，复查起点须大于第一轮终点。该容差只判定进展，调试开销和时钟偏差未校准。",
        md_table(["实物", "首次读数", "不重烧复查", "SysTick LOAD", "短测"], samples),
        md_table(["板", "心跳地址", "ELF 摘要前缀", "Flash 有效 B", "RAM 装载及预留 B", "装载段数"], images),
        "从同一批示例包重建目标，由 `ss verify` 和 `ss-verify` 独立核对。"
        "实际写入前比对源文件、配置、SDK 输入和包内的 ELF、HEX、BIN、镜像清单，从目标 ELF 取唯一的 4 字节心跳符号。"
        "按板型、探针和受测映像确认目标，两轮均核对每个装载段、向量表、时钟选择、缓存状态与 CFSR。"
        "G474RC 使用标称 256 KiB 上限，三板示例均限定在开头 128 KiB。"
        "本工程的仿真启动判据为 `TICKS 3`，无法代替上述休眠后唤醒观察。",
        "## 写入前与写回后的跨语言数据流",
        "在切换到 Standard 前先验证原 [Protected 镜像](PIPELINE.md)及累计帧数。"
        "完成心跳试验后，重新写入同一板型原来的 `pipeline`，核对静态检查、Lean、应用映像和 Flash 读回。"
        "表中是两次独立启动的累计帧数。重新烧录会清零运行状态，不能将前后两段计数相加。",
        md_table(["板", "切换前的帧数", "写回后的帧数", "写回 ELF 摘要前缀", "复查"], recovery),
        "前后每对帧数均递增，主机重算的均值匹配。应用错误字段和快照时的 CFSR 均为 0。"
        "最后一次采集后恢复 CPU 运行。这些时点不能证明中间没有复位，也不能保证持续运行、截止时间或物理最坏耗时。",
        md_table(["板", "切换前 UTC", "心跳首轮 UTC", "心跳复查 UTC", "写回后 UTC"], times),
        "## 离线复现",
        f"示例构建使用 `{fixed['revision']}` 的发布配置主机工具，具体摘要见制品标识。"
        "下列命令复核存档及反例，不连接探针。复核 ZIP 还需要原工程包，详见[Windows](../WINDOWS.md)。",
        "```powershell\npython tests/acceptance/minimal_bench.py --check\npython tests/host/minimal_checks.py\n```",
    ]) + "\n"
