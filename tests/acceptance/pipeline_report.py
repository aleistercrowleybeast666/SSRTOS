"""Render the separate end-to-end board check for the shipped application."""
from boards_report import BOARDS, md_table
from pipeline_bench import review


def render(data):
    checked = review(data)
    samples, images, clocks = [], [], []
    for key, (short, model, _, mhz, _) in BOARDS.items():
        entry = data["boards"][key]
        ref = entry["image"]
        samples.append([f"[{short}]({short}.md)", *[f"{n} / {mean}" for n, mean, _ in checked[key]], "PASS"])
        images.append([model, f"`{ref['elf'][:16]}`", f"`0x{entry['address']:08x}`",
                       f"{ref['flash']:,}", f"{ref['ram']:,}", len(ref["segments"])])
        clocks.append([short, mhz, entry["cpu"]["systick_load"], entry["program"]["flash_kib_observed"],
                       entry["utc"], entry["again"]["utc"]])
    return "\n\n".join([
        "# Protected 示例工程上板复核",
        "[验收导航](README.md) · [Windows 工程包](../WINDOWS.md) · [操作步骤](../BENCH_RUNS.md) · [两轮原始数值](../../tests/acceptance/validation/pipeline.json)",
        "使用工程包中的 `pipeline`，验证从源码重建、烧录、实物读回到跨语言样本处理的完整流程。"
        "原有 104 个工况的清单和统计保持不变，本页单列三次补充实验。本页两轮中每块板只在第一轮写入，第二轮依据原烧录凭据复查。后来的切换和写回见[最小工程实测](MINIMAL.md)。没有运行长期稳定性试验。",
        "## 观测",
        "单元格为累计帧数 / 滤波均值。每轮读两次，主机设置两次采集间隔为 2,150 ms。每次暂停 CPU 并要求两份 RAM 读数相同，结束后恢复执行。两轮之间不重新烧录。"
        "所有采样的应用错误字段均为 0，每轮采集读取的 CFSR 均为 0。",
        md_table(["板型", "首轮起", "首轮止", "复查起", "复查止", "短测结论"], samples),
        "每轮都要求首次计数至少为 16，末次计数严格增加，第二轮起点大于第一轮终点。均值必须与主机从初始状态独立重算的值一致。"
        "没有逐帧采样，不能确认每一帧的截止时间、所有瞬态以及复查之后的状态。暂停和 USB 通信使两个时间点间的主机时长不适合推算硬实时性能。",
        "## 输入与目标身份",
        md_table(["芯片", "ELF 摘要前缀", "观察对象地址", "Flash 有效 B", "预留 RAM B", "读回装载段数"], images),
        md_table(["板型", "HSI 标称 MHz", "SysTick 重载值", "密度读回 KiB", "首轮完成 UTC", "复核完成 UTC"], clocks),
        f"使用本地 SDK 检查点 `{data['build_revision']}` 的 Windows CLI 与独立复核器。"
        f"工程输入中的 SDK 文件与 `{data['board_inputs'][:12]}` 基线相同。每个工程单独复核模式、编译结果、Lean 和最终镜像，再比对包内的目标 ELF、BIN、HEX 与镜像清单。"
        "实际写入的是普通构建目录中通过复核的目标 ELF。三块板均用已核对的有线 CMSIS-DAP。逐一比对探针、CPU、芯片、保护状态及装载范围。随后从目标回读所有装载段，与目标 ELF 比对。探针序列号和原始编程日志留在本地。",
        "G474RC 采用 256 KiB 标称容量，所有目标使用首 128 KiB 布局。更换固件前，G474 旧定时器镜像运行中的 SWD 读回出现差异。暂停快照重读后各装载段相符，原因未确定。首次差异不作有效数据。"
        "没有改变保护选项，没有经由 ESP32 烧录，没有使用外部器件或应用输出引脚。",
        "## 判据与复核范围",
        "[配置](../../tests/acceptance/pipeline/system.toml)为每个应用静态分配一个 20 tick 窗口，60 tick 一帧，节拍频率 500 Hz。"
        "[C 采样端](../../tests/acceptance/pipeline/source.c)每帧加 307 后取低 12 位。"
        "[Rust 滤波端](../../tests/acceptance/pipeline/filter.rs)计算新样本和上一次均值的整数平均值。"
        "[C 观察端](../../tests/acceptance/pipeline/observer.c)核对消息代次、值域以及前 16 帧的序号和参考向量。"
        "第 14 帧的输入跨过 4095。仿真在第 16 帧以零故障结束，真实固件继续执行。",
        "软件在每轮采样前核对独立观察应用的 ELF 摘要，从该 ELF 提取 `s_pipeline` 的符号地址，并确认 12 字节对象位于该应用的私有数据区。"
        "下列离线命令重新核对已存结果和反例。命令不连接硬件，复测方法见[台架步骤](../BENCH_RUNS.md)。",
        "```powershell\npython tests/acceptance/pipeline_bench.py --check\npython tests/host/pipeline_checks.py\n```",
    ]) + "\n"
