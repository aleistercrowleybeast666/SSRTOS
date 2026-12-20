"""Report instruction counts for the selected, independently rechecked exception prefixes."""
from collections import Counter

from boards_report import BOARDS, md_table
from irq_prefix import check, ENTRIES
from replay import require


def render(data, refs):
    edges = check(data, refs)
    labels = {"compare": "TIM5 比较，活动账户", "tick": "SysTick", "switch": "PendSV 保存栈帧",
              "reject": "PendSV 拒绝栈帧后隔离", "fault": "应用故障后隔离", "svc": "SVC 服务起点"}
    groups = [("不带计费跟踪", False), ("带计费跟踪", True)]
    runs = data["runs"]
    rows, addresses = [], []
    for role in ENTRIES:
        for label, traced in groups:
            values = Counter(tuple(v[role]["upper"]) for key, v in runs.items()
                             if refs["runs"][key]["trace"] == traced)
            for limits, count in sorted(values.items()):
                rows.append([labels[role], label, count, *limits])
    for code, (short, *_) in BOARDS.items():
        for case in ("records", "quota"):
            key = code + "-" + case
            pair = runs[key]["compare"]
            addresses.append([f"[{short}]({short}.md)", case, "`" + refs["runs"][key]["elf"][:12] + "`",
                              f"`0x{pair['entry']:08x}`", f"`0x{pair['stop']:08x}`", len(pair["calls"])])
    require(sum(row[2] for row in rows) == len(runs) * len(ENTRIES), "missing handler")
    return "\n\n".join([
        "# 从异常入口到 TIM5 读数",
        "[验收导航](README.md) · [八项时间指标](TIMING.md) · [实测扣费轨迹](TRACE.md) · [向量与制品](OBJECTS.md) · [逐项记录](../../tests/acceptance/validation/irq_prefix.json)",
        f"按 {len(runs)} 个已核对的 Protected 目标 ELF，比对 {len(runs) * len(ENTRIES)} 组入口和读数位置。"
        "结论是给定指令图的条件计数上界。没有得到任何芯片上的周期或微秒上界。[P24](PROTECTION.md#p24)、"
        "[P25](PROTECTION.md#p25) 和 [P41](PROTECTION.md#p41) 仍为 UNKNOWN。",
        "## 入口和终点",
        "从所列处理程序执行 `cpsid i` 开始。前五种路径在 [end_interval](../../arch/arm/quota.rs#L117) 调用的 "
        "`stamp` 中读出 [TIM5_CNT](../../platform/stm32/src/budget.rs#L11) 时结束，含此次读取。"
        "该时间戳用于随后结算。SVC 单列至 [服务起点](../../arch/arm/runtime.rs#L652) 的采时，未涵盖整个系统调用。"
        "有跟踪时，[日志入口](../../arch/arm/quota_trace.rs#L18)先读同一个寄存器，须继续跟踪到目标调用上下文。",
        md_table(["路径", "构建", "镜像数", "指令位置 N", "数据访问数 D", "MSP 变化上界（字节）"], rows),
        "每种路径按费用相同的镜像分组。三个平台各有 11 个普通工况和 4 个跟踪工况。跟踪版 SysTick 的两种栈用量分别对应 "
        "`quota` 与 `adc_trace`、`io_trace`、`lock_trace`。跨镜像比较同时受工程配置影响，不能把两列差值当作固定的插桩成本。",
        "- **N** 按路径累加指令位置。两个方向都可选的分支取上界，IT 条件内的指令保留计数。调用和返回按直接调用点匹配。\n"
        "- **D** 按指令显式读写数据的项数累计。单个字节和单个字各计一次，多寄存器指令按列出的寄存器个数计。未计算取指、总线拆分、Cache 行填充或硬件自动压栈。\n"
        "- **MSP** 从入口处的主栈指针开始，累加显式压栈、出栈和常量栈调整的最大向下变化，单位为字节。未包含异常自身入栈、其他处理程序嵌套、PSP、函数访问的对象边界或读数以后的栈用量。不能据此缩小整个内核的栈预留。",
        "## 这些计数可以怎样使用",
        "若每个指令位置的基础费用最多为 `s`、每次显式数据访问的附加费用最多为 `d`，其余费用共不超过 `o`，三者同单位且非负，则该模型中的总费用不超过 `o + N × s + D × d`。"
        "这些参数仍需分别验证。比较命中到进入处理程序之间可能有的屏蔽、优先级干扰、异常入栈和时钟误差都未计入 N。"
        "读数后还有扣费、清理、调度和恢复。耗尽账户、别的异常先完成扣费以及新窗口的启动要分别分析。",
        "各路径沿实际分支进入对应终点。对非正常退出、启动首调、无活动账户时的比较中断、内核致命错误与 panic 不作到达保证。"
        "正常和拒绝栈帧分支各算一次。只覆盖执行到指定读数的路径，假设函数正常返回、栈和控制流有效、未发生额外嵌套或停机。"
        "中间寄存器和内存状态依赖编译器约定。未穷举间接调用或任意指令集。",
        "## 位置样例与证据",
        md_table(["板型", "工况", "ELF 摘要前缀", "比较入口", "计费读数", "此时直接调用深度"], addresses),
        "表中地址仅对对应 ELF 有效。同一读数地址也可被其他调用点使用。[原始记录](../../tests/acceptance/validation/irq_prefix.json)保留各入口、调用栈中的调用地址、读数地址、排除类别和压缩的直线指令块。"
        "每块依次保存 N、D、相对入口的最大 MSP 变化和后继块编号。最后一块为入口，编号 0 为读数终点。",
        f"[检查程序](../../tests/acceptance/irq_prefix.py)从 objdump 输出构造上下文相关的控制流图。相同的费用图去重后剩 {len(data['graphs'])} 份，"
        f"共 {sum(map(len, data['graphs'].values()))} 块。对照 {len(edges)} 条不同的计数关系，"
        "[Lean](../../tests/acceptance/SSPrefix.lean)检查局部不等式、正费用下的严格递减和任意有限路径的组合上界。"
        "Lean 不解释机器指令。ELF 解码、指令到图的映射、筛选规则与地址对应仍依赖 Python、反汇编器和人工复核。",
        "## 离线复核",
        "```powershell\npython tests/acceptance/irq_prefix.py --check\npython tests/host/prefix_paths.py\npython tests/acceptance/irq_prefix.py --check --prove\n```",
        "第一条核对输入及图记录。第二条使用[全路径枚举](../../tests/host/prefix_paths.py)独立计算三项上界。第三条额外调用 Lean 4.19.0，核对图的证明并拒绝正费用自环。"
        "手头有与基线逐字节一致的 45 份目标时，用 `--elf-root` 指向含 `板名-工况/.ss/build` 的目录，替换 `--check`。"
        f"该操作会重新反汇编、比较归档结果并检查 {sum(data['controls'].values())} 个内存中的变体。仅用记录不能代表重新反汇编。"
    ]) + "\n"
