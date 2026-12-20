"""Summarize checked properties of the actual R1 image set."""
from boards_report import BOARDS, md_table
import protected_elf


def objects(data, board):
    protected_elf.check(board.data, data, board.matches)
    summary, examples = [], []
    for key, (short, model, *_) in BOARDS.items():
        profiles = {k.split("-", 1)[1]: value for k, value in data["runs"].items() if k.startswith(key + "-")}
        runs = list(profiles.values())
        cases = len(runs)
        checks = sum(n for k, n in data["controls"].items() if k.startswith(key + "-"))
        summary.append([f"[{model}]({short}.md)", cases, sum(v["trace"] for v in runs),
                        sum(len(v["apps"]) for v in runs), sum(v["threads"] for v in runs),
                        len(set(c for v in runs for c in v["stubs"])),
                        sum(len(v["stubs"]) * (1 + len(v["apps"])) for v in runs),
                        sum(v["instructions"] for v in runs), checks])
        for case in ("lifecycle", "quota"):
            entry = profiles[case]
            sites = entry["sites"]
            examples.append([short, case, "`" + entry["elf"][:12] + "`",
                             *[f"`0x{addr:08x}`" for addr in (sites["mask"]["ss_budget_irq"],
                                sites["unmask"]["ss_budget_irq"], sites["mask"]["PendSV_Handler"],
                                sites["unmask"]["restore"], sites["registers"]["CONTROL"])]])
    subsets = list(data["runs"].values())
    rust, gcc = [sum(row["compilers"][i] for row in subsets) for i in (0, 1)]
    return "\n\n".join([
        "# Protected 实板制品的选定指令核对",
        "[保护矩阵](PROTECTION.md#p35) · [源码检查](SOURCE.md) · [计费采样](TIMING.md) · [异常入口到读数](IRQ.md) · [判定程序](../../tests/acceptance/protected_elf.py) · [完整位置与摘要](../../tests/acceptance/validation/protected_elf.json)",
        f"对三板 45 个 Protected 工况的最终 ELF、BIN、独立应用、生成文件及编译命令进行离线复查。全部对应同输入的板上记录，固件输入修订 `{data['revision'][:12]}`。此步没有重新烧录。反汇编工具为 {data['disassembler']}。",
        md_table(["平台", "镜像", "含插桩", "独立应用", "线程", "不同调用号", "入口副本", "选定指令", "反例"], summary),
        "表中应用和线程按镜像计数，同一源文件在多个工程中会出现多次。入口副本包括主映像和每个应用的 .ss_abi 表。选定指令为逐条核对的入口和辅助例程指令数，未统计指令运行次数。反例数量单列。",
        "## 检查了什么",
        f"1. 对照[基线](../../tests/acceptance/validation/firmware.json)的原始命令与工程、系统配置、内核和工具链摘要。逐一核对 {rust} 条 rustc 和 {gcc} 条 Arm GCC 编译或链接命令的目标、O0、禁 LTO 与相应选项，确认每个工程存在指定 Lean 命令和硬件计费宏。这一检查不能替代实际工具执行证据。",
        "2. 读取主 ELF、独立应用 ELF 与二进制。检查复位和 MSP、所有核心与外部向量槽、保留槽、Thumb 地址、真实比较 IRQ 50 在表中第 66 号槽独占。核对应用分区互斥、每个线程入口和栈分配、主程序装入的应用字节。栈保留量无法给出最高实际水位。",
        "3. 在 [syscalls.S](../../arch/arm/syscalls.S) 中解析声明，对照每个已编入调用的入口地址、操作号、SVC 号和返回序列。线程退出使用 `udf #0` 拦住错误返回。排除仿真结束入口。逐个比较应用 ABI 副本。不覆盖未选中的所有调用或每个调用在 Rust 端的完整语义。",
        "4. 对照 [entry.S](../../arch/arm/entry.S) 逐条核对复位、SVC、SysTick、PendSV、恢复、坏栈、合并的故障入口、预算与普通 IRQ、按块填充及空闲循环。复核保存前的栈判定、从内核返回值恢复异常返回字、基本帧清浮点寄存器、零表地址与 128 字节内容、异常号传递和有条件的栈来源。普通镜像 126 条，带 SSBT1 插桩的镜像 165 条。",
        "5. 枚举最终 .text 反汇编中识别的屏蔽指令和系统寄存器写入。检查 [MPU 切换](../../arch/arm/mpu.rs) 选择特权、更新 CONTROL、执行 ISB、设置三处区域和屏障例程的调用位置。每个镜像有八个 CPSID 和六个 CPSIE 位置。PendSV 和故障路径共用恢复尾部，内核致命错误路径保留屏蔽并等待，不能用简单配对计算延迟。",
        "## 如何将采样位置对应到实物",
        md_table(["板型", "工况", "ELF 前缀", "比较关中断", "比较开中断", "PendSV 关中断", "恢复开中断", "写 CONTROL"], examples),
        "这里的地址为该制品的指令地址。表中 lifecycle 没有时间插桩，quota 有插桩。带插桩的外部 IRQ、预算、SysTick、PendSV 和合并故障入口从关中断到调用记录函数还要执行保存、装载槽号和调用。SVC 普通路径还要识别 PSP。离开记录函数到开中断之间仍需恢复寄存器。测量区间没有包含整段关中断时间，还需要证明进入和返回路径、处理器、存储器、其他异常及总线等待上界。",
        "## 反例与边界",
        "每块板在 lifecycle 和 quota 上各做 31 个反例。在内存中改变检查输入中的向量位置、系统调用表、栈与浮点恢复步骤、缺失屏障、计时插桩类型、屏蔽点、空闲线程编号或编译选项，确认对应检查拒绝。反例没有写回文件或芯片。每个制品原有的 ELF 摘要仍先行核对。",
        "核对依赖 Arm GNU 对指令和代码 / 数据区的识别、保存的符号表、编译命令与产物的对应关系。选择的例程只覆盖部分 .text，并未为所有路径建立控制流证明。尚不能推出完整汇编语义、编译器正确性、硬件屏障效果、异常等待上界或所有应用的故障行为。[P41](PROTECTION.md#p41) 仍为 UNKNOWN。",
        "## 离线复现",
        "```powershell\n# 只检查版本、摘要、表结构和归属，不需要保留的原 ELF\npython tests/acceptance/protected_elf.py --check\n# 重新生成一项、调用 ss build 和 ss verify，再反汇编\npython tests/acceptance/protected_elf.py --build target/inspect-new --case f407ve-lifecycle\n# 对已经重建过的工况先验证再比较\npython tests/acceptance/protected_elf.py --relocated target/inspect-new --case f407ve-lifecycle\n```",
        "省略 `--case` 时选择全部 45 项。`--original` 仅用于保有完整原始命令及文件的目录。`--relocated` 和 `--build` 使用[换根比较](../../tests/acceptance/README.md)且须先通过独立制品检查，不覆盖 [F44](FUNCTIONS.md#f44) 的原始路径差异。`--check` 只能核对存档一致性，不会读回真实 ELF 或运行编译器。",
    ]) + "\n"
