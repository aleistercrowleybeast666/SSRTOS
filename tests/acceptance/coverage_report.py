"""Render per-configuration host coverage. Never turn it into an ARM coverage claim."""
import coverage_c
from boards_report import md_table
from replay import require


def scope(data):
    coverage_c.validate(data)
    rows = []
    labels = ("branches", "mcdc", "lines", "functions")
    tests = data["runs"]
    for key in coverage_c.BUILDS:
        result = tests[key]
        name = f"[{key}](../../{result['harness']})"
        target = result["source"]
        rates = ["/".join(map(str, result["counts"][k])) if result["counts"][k][1] else "N/A" for k in labels]
        gaps = " · ".join(f"[{line},{col}](../../{target}#L{line})" for line, col in result["missed_pairs"])
        rows.append([name, f"[{target.split('/')[-1]}](../../{target})", *rates, gaps or "—"])
    for key in ("shell_1", "shell_2"):
        require(tests[key]["folded"] == [[251, 9, "true"]], "review shell constant expressions")
    require(tests["shell_1"]["missed_pairs"] == [[255, 41]] and not tests["shell_2"]["missed_pairs"],
            "review route-dependent condition")
    require(tests["console_tx"]["counts"]["mcdc"] == [11, 11]
            and tests["console_tx"]["counts"]["branches"] == [50, 50], "review new console cases")
    notes = [
        "# 主机条件与分支覆盖",
        "[验收导航](README.md) · [源码边界](SOURCE.md) · [P44](PROTECTION.md#p44) · [编译与测试](../../tests/acceptance/coverage_c.py) · [输入、完整计数与遗漏位置](../../tests/acceptance/validation/coverage_c.json)",
        "## C 源文件",
        f"主机使用 LLVM {data['tools']['clang']}。Clang 以 `-O0 -fprofile-instr-generate -fcoverage-mapping -fcoverage-mcdc` 编译受测文件。测试框架不计入分母。传输、服务调用和时钟由主机替身提供，没有通过测试框架访问物理串口或传感器。",
        "数据为已覆盖 / 总数。MC/DC 要求能观察到单个原子条件独立改变决策结果。分母为 LLVM 在这个配置识别的条件数。没有可度量的复合条件时为 N/A。不同测试程序和构建的覆盖率分别给出。",
        md_table(["测试程序", "受测文件", "分支", "MC/DC", "行", "函数", "缺少条件对的行、列"], rows),
        "### 如何复核缺口",
        "- 单路和双路分别重新构建和复核 Shell 工程，再用各自生成的路由头文件编译相同的 SDK 源码。两者均有路由，LLVM 折叠了 [251 行](../../sdk/c/src/ss_shell.c#L251) 的空表分支。导出文件保留了它的零计数，统计分母排除该侧。分别保存折叠位置和真正未走到的分支。",
        "- 单路的 [255 行](../../sdk/c/src/ss_shell.c#L255) 只有第一轮的路由项有效。第一轮发生输出溢出后，下一次检查先遇到表尾，短路跳过状态判断。双路的第二个有效条目可以观察这个差异。单路仍保留 92/93。结果不需要通过构造错误的配置强行补齐。",
        "- console 保留原有断流、编辑、重同步用例。console_tx 新增计数回绕、发送阻塞至第 49 个节拍成功、第 50 个节拍停止重试、拒绝高位字节和超长行、各命令返回码，逐字节核对提示与输出。两个测试使用同一份真实 [console.c](../../examples/shell/console.c)，测试驱动不同。",
        "- MAX6675 和 TMP102 为示例或社区代码。这里仅覆盖所列运算和接口调用，不能保证线路、传感器或社区包可靠。主机的分支统计不能迁移到编译器输出的 ARM 代码。",
        "## 复查 C 条件覆盖",
        "```powershell\n# 只核对清单与位置\npython tests/acceptance/coverage_c.py --check\n# 重新运行并与归档比较，指定一个新的目录保留逐行注释\npython tests/acceptance/coverage_c.py --work target/coverage-review\n```",
        "需要可用的 ss 工具和工程构建环境。可通过 `--llvm-bin` 指向含 clang、llvm-profdata、llvm-cov 的 LLVM MinGW 目录。当前结果未覆盖内核与特权固件的全部 MC/DC，P44 仍缺独立审查和其他覆盖证据。",
    ]
    return "\n\n".join(notes) + "\n"

def kernel_scope(data, guards):
    import condition_guards
    import coverage_kernel

    coverage_kernel.validate(data)
    condition_guards.check(guards)
    rows = []
    cumulative = [0] * 3
    directions = 0
    for path, row in data["files"].items():
        directions += 2 * row["sites"]
        cumulative = [a + b for a, b in zip(cumulative, row["stages"], strict=True)]
        raw = ["%d/%d" % tuple(pair) if pair[1] else "—" for pair in row["raw"]]
        rows.append([f"[{path.split('/')[-1]}](../../{path})", 2 * row["sites"], *row["stages"], *raw])
    total = sum(r["passed"] for r in data["tests"].values())
    require(total == 46 and cumulative == [332, 370, 381] and directions == 384, "update coverage explanation")
    notes = [
        "## Rust 内核源码中的条件方向",
        "[覆盖程序](../../tests/acceptance/coverage_kernel.py) · [每个位置的计数](../../tests/acceptance/validation/coverage_kernel.json) · [独立的固定版边界测试](../../tests/acceptance/kernel_limits.rs) · [队列检查](../../tests/acceptance/queue_audit.rs)",
        "使用主机版调试构建，Rust 1.93.0-nightly，LLVM 21.1.5，开启 `-Cinstrument-coverage -Zcoverage-options=condition`。校准程序包含两个短路条件，预期四个方向中三个被观察到，实际为 3/4。该构建未进入固件。数字只表示工具导出的条件方向，不具备 Rust MC/DC、目标指令或所有泛型实例的覆盖含义。",
        "将公共内核源码中 LLVM 报出的每个条件按文件、起止行列定位，一个位置有真和假两个方向。计数范围为 kernel/src 下的六个实现文件，排除文件末端条件编译的测试模块和外部测试代码。lib.rs 只声明模块和导出。编译器未导出的位置也不在分母中。",
        md_table(["源码", "总方向", "原测试", "加入边界", "再加结构", "原始条目 A", "原始条目 B", "原始条目 C"], rows),
        "前三个结果列是源码位置的累积观察。一个方向只要在某个实例中出现一次就记录一次。右侧三列分开保留每批由 LLVM 导出的原始方向条目，含未被调用的泛型实例与重复位置。保留覆盖节需要关闭本次主机测试链接的节回收。不能把右侧计数当作固件分支分母。",
        "1. A 为原内核的 35 个单元与集成测试，共观察到 332/384。计费和日历分别重放 3,627 和 4,992 行，输出摘要与已存的模型差分结果一致。",
        "2. B 为 8 组公共接口边界测试，加入后为 370/384。包括非法构造参数被断言拒绝、无效调用没有改变余额、定时器回绕、无效重新装载后原定时器仍有效、同一 DMA 通道上的非重叠二次申请等。主机可捕获断言，目标端仍须在配置阶段拒绝这些参数。",
        "3. C 在单独测试模块中编译同一个 scheduler.rs，对 13 种结构错误执行 3 组自检，累计观察到 381/384。只调用一致性检查，没有从损坏的队列调度。C 的贡献单列，不能推断正常程序或 MPU 允许这种修改。B 与 C 另在固定版 Rust 1.90.0 上关闭插桩复测，11 组均通过。",
        "每个位置的 `directions` 依次记录起止行列和 A / B / C 各三项计数。每组三项为 LLVM 条目数、真方向至少出现一次的条目数、假方向至少出现一次的条目数。`partial` 表示仅部分条目命中，`missed` 表示没有命中。Windows 上 LLVM 使用两种分隔符，按解析后的同一文件定位，仍保留路径形式数。汇总检查重新计算所有分母和遗漏。",
        "### 三个没有观察到的方向",
        "[Lean 条件模型](../../tests/acceptance/SSConditions.lean) · [绑定与复查](../../tests/acceptance/condition_guards.py) · [定理、位置和输入摘要](../../tests/acceptance/validation/condition_guards.json)",
        md_table(["位置和方向", "在什么条件下可排除", "仍须核实的实现关系"], [
            ["[scheduler.rs 349](../../kernel/src/scheduler.rs#L349) `pick != NONE` 为假",
             "前一线程在就绪队列内且掩码允许时，有限搜索能找到候选。全放行路径的第一个非空队列也有队首",
             "位图枚举对应非空队列，链表长度不超过线程数，当前 ID 与状态一致。模型没有证明每次修改链表均保持这些条件"],
            ["[time.rs 86](../../kernel/src/time.rs#L86) `self.remaining == 0` 为真",
             "有限账户的供给检查或高精度授权大于零时，剩余值为正。无预算的账户由左侧条件短路",
             "所有进入 charge 的路径遵守许可检查，余数小于单位，检查到扣费间不被另一个结算修改"],
            ["[time.rs 394](../../kernel/src/time.rs#L394) `!r.complete` 为假",
             "作业完成把倒计时清零。对初始化、重新释放、完成、推进、保持的任意有限序列，若本次推进前倒计时非零，则该作业仍未完成",
             "实现里没有额外状态写入。实际推进不跨越首个事件，计数不会下溢，完成与下一次释放的先后次序符合模型"],
        ]),
        "这三个方向仍按未覆盖记录。Lean 只证明表中模型的条件性结论。未将其作为机器码不可达证明或覆盖豁免。每次复查要求输入源码、遗漏的行列与谓词文本、Lean 版本和公理清单一致。",
        "### 复现内核专项",
        "```powershell\n# 核对归档输入，无须插桩工具或探针\npython tests/acceptance/coverage_kernel.py --check\npython tests/acceptance/condition_guards.py --check\n# 使用当前 rustc 单独执行新增的 11 组测试\npython tests/acceptance/coverage_kernel.py --stable\n# 运行 Lean 4.19.0\npython tests/acceptance/condition_guards.py\n# 独立重跑 Windows GNU 主机插桩并比较保存的结果\npython tests/acceptance/coverage_kernel.py\n```",
        "插桩环境见[测试依赖和复现说明](../../tests/acceptance/README.md)。它仅用于维护者的这个专项，不参与一般工程构建。修改过内核后应以新的 `--save` 路径留存，不应覆盖旧记录。",
    ]
    return "\n" + "\n\n".join(notes) + "\n"
