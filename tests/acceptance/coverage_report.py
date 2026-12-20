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
