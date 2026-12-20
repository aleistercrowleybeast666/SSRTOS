"""Generate or compare the scoped acceptance reports without connecting to hardware."""
import argparse
from collections import Counter
import csv
from pathlib import Path

import application_suite
import coverage_report
import objects_report
import prefix_report
import pipeline_report
import minimal_report
import complexity_report
import baseline
from boards_report import BOARDS, Evidence, md_table
import host_evidence as host
from matrices import FUNCTIONS, PROTECTION, VAL, assess, render, short_status
import relocate
import replay
import viewer
from replay import require


DEST = baseline.ROOT / "docs/acceptance"
WITNESSES = baseline.DEFAULT.parent
HOST_IDS = {cmd: f"H{i:02}" for i, cmd in enumerate(host.COMMANDS, 1)}
COMMON = ("core", "kernel", "app", "comm", "driver", "dynamic", "service")
RUNTIME = ("arch/arm", "platform/stm32", "sdk")
GROUPS = {
    "rust": "Rust 工作区", "ports": "移植源码和目标文件", "cpu": "CPU 代理和汇编",
    "bench": "台架离线复核", "interfaces": "开发接口", "devices": "设备权限和分步操作",
    "artifacts": "独立映像和增量变更", "models": "模型与实现", "templates": "模板和示例",
    "records": "归档和历史", "peripherals": "外设控制", "ipc": "通信与服务",
    "deadlines": "时限和配置", "traces": "轨迹与异常",
}


def read(name):
    return replay.read(WITNESSES / (name + ".json"))


def inspect_editor(editor):
    baseline.file_map(baseline.ROOT, editor["files"], "editor")
    before, browser, desktop = (editor[k] for k in ("earlier", "browser", "windows"))
    require(editor["hardware"] == "N/A" and before["status"] == "FAIL" and "timeout" in before["reason"]
            and replay.utc(before["log"]["last_write_utc"]) < replay.utc(browser["log"]["last_write_utc"])
            and all(replay.digest(r["log"]["sha256"]) for r in (before, browser, desktop)),
            "unverified editor attempts")
    require(browser["status"] == desktop["status"] == "PASS" and len(browser["checks"]) == 29
            and all(v.startswith("PASS ") for v in browser["checks"] + desktop["checks"])
            and desktop["native"]["ok"] is True and len(desktop["native"]["checked"]) == 14
            and {"language", "light-dark", "build", "verify", "identify-plan"} <= set(desktop["native"]["checked"])
            and desktop["vscode"]["checks"] == "passed" and desktop["vscode"]["commands"] == 23
            and all(replay.digest(desktop[k]) for k in ("vsix", "native_exe")), "incomplete editor evidence")


def inspect_source(inventory):
    baseline.file_map(baseline.ROOT, inventory["sources"], "source metrics")
    require(inventory["threshold"] == 15 and inventory["complete_review"] == "UNKNOWN"
            and set(inventory["reports"]) == {"functions.csv", "unsafe_asm.csv"}, "inventory scope")
    for name, old in inventory["reports"].items():
        require(old == host.sha_file(WITNESSES / name), "changed source review " + name)
    with (WITNESSES / "functions.csv").open(encoding="utf8", newline="") as f:
        scores = list(csv.DictReader(f))
    with (WITNESSES / "unsafe_asm.csv").open(encoding="utf8", newline="") as f:
        sites = list(csv.DictReader(f))
    require(set(inventory["layers"]) == {r["layer"] for r in scores}
            and all(r["layer"] in inventory["layers"] for r in sites), "changed layer set")
    for name, row in inventory["layers"].items():
        score_set = [int(r["estimate"]) for r in scores if r["layer"] == name]
        review = Counter(r["kind"] for r in sites if r["layer"] == name)
        require(len(score_set) == row["functions"] and max(score_set) == row["maximum"]
                and sum(n > 15 for n in score_set) == row["above"]
                and dict(review) == row["tags"] and sum(review.values()) == row["sites"], "changed layer " + name)
    return [r for r in scores if int(r["estimate"]) > 15 and r["layer"] in RUNTIME]


def templates(pack):
    images, starters = pack["STM32"], pack["starters"]
    builds, sims = host.check_templates(images, host.check_checks(pack["host"]["sessions"])[host.EXAMPLES])
    rows = []
    for name, b in sorted(builds.items()):
        tag = f'<a id="{name}"></a>[{name}](../../examples/{name})'
        sim = "PASS" if name in sims else "N/A · SS512"
        rows.append([tag, b["target"], b["mode"], b["flash_programmed"], b["ram_reserved"],
                     b["artifact"], sim, "`" + b["elf_sha256"][:12] + "`"])
    lines = ["# Cortex-M 工程模板",
             "[验收导航](README.md) · [完整模板结果](" + VAL + "STM32.json) · [新建选项](" + VAL + "starters.json)",
             f"{len(builds)} 个 STM32 目标模板从无 .ss 目录的副本编译。每个目标都核对了 Flash 布局、ELF 和二进制摘要，{len(sims)} 个另有可运行仿真。物理设备初始化的四个模板 f103_adc、sd_read、sd_fat、stepped_io 均按预期拒绝仿真。SS512 没有产生仿真通过记录。",
             "使用 `ss new <新目录> <模板>` 创建副本。表中型号为默认模板。Flash 和 RAM 为目标镜像字节数，含应用、内核、静态栈和预留空间。左侧模板可打开原始配置。仿真执行不能证明板级外设。",
             md_table(["模板", "目标", "模式", "Flash B", "RAM B", "制品", "仿真", "目标 ELF 前缀"], rows),
             "## 按 MCU 新建的 25 个无引脚选项",
             "示例命令为 `ss new target/Demo minimal --mcu STM32F407VET6`。每个条目经过独立构建和校验。相同模板名不表示与台架工况相同。单元格为 Flash / RAM 字节数，破折号表示未声明这个选项。",
             md_table(["模板", *host.MCUS], [[name, *[next((f"{r['flash']} / {r['ram']}" for r in starters
                       if r["template"] == name and r["mcu"] == part), "—") for part in host.MCUS]]
                       for name in host.GENERIC]),
             "## 交互与制品专项",
             "对照上表的 shell、rust_console、comprehensive 普通 ELF 和 protected_records 仿真 ELF。普通固件接 QEMU UART2，C 控制台 51 次请求、Rust 控制台 54 次、六应用闭环 40 次。另运行 Shell 解析器边界、独立制品 17 项反例和定长消息布局 12 项反例。",
             "[专项记录](" + VAL + "applications.json) · [复跑脚本](../../tests/acceptance/application_suite.py) · [服务指南](../SERVICE_GUIDE.md)"]
    return "\n\n".join(lines) + "\n"


def source_report(inv, over):
    rows = []
    for label, item in inv["layers"].items():
        path, line, function = item["example"]
        rows.append([label, item["files"], item["functions"], item["above"], item["maximum"],
                     f"[{function}](../../{path}#L{line})", item["sites"]])
    detail = [[r["layer"], r["estimate"], f'[{r["function"]}](../../{r["source"]}#L{r["line"]})',
               f'`{r["source"]}` L{r["line"]}'] for r in sorted(over, key=lambda r: -int(r["estimate"]))]
    lines = [
        "# 内核和移植源码复核",
        "[验收导航](README.md) · [按目标配置拆分](COMPLEXITY.md) · [范围与摘要](" + VAL + "source_review.json) · [函数表](" + VAL + "functions.csv) · [unsafe 和汇编位置](" + VAL + "unsafe_asm.csv)",
        "## 分层结果",
        "圈复杂度估计一个函数中独立控制流路径的数量。这里用语法树估算，起点为 1，条件、循环、短路逻辑、问号传播、匹配分支和守卫等会增加计数。超过 15 是本次复核线，不代表测得时延或一定存在错误。下表把主机工具、应用侧 SDK 和运行时分开。",
        md_table(["层", "文件", "函数", "超过 15", "最大", "最高项示例", "待审位置"], rows),
        "脚本按当前固件基线中列出的 C、Rust 与 ARM 汇编源文件扫描，过滤测试模块和单独测试文件。扫描的是声明源，包含条件编译分支，未穷举宏展开、生成代码、所有头文件、预编译库和依赖。汇编每个文件列一项，Rust 另列 unsafe、外部声明、可变静态和内联汇编。未列出 Rust unsafe 不代表不存在外设或硬件假设。",
        "## 优先审查的运行时与 SDK 函数",
        md_table(["层", "估值", "函数", "位置"], detail),
        "### 如何处理这些函数",
        "1. 优先审查 MPU 布局、syscall、overrun 和涉及取消的分支。先固化拒绝条件、状态变更顺序及错误返回值。拆分后按相同输入对照结果，再核对异常帧、栈和屏蔽时长。",
        "2. 对服务和 IPC 分派按服务族分出纯检查与执行函数。保留入口的身份及输出范围核对。以 IPC 组合、权限、持锁故障、重建和预算轨迹作回归。不要把分支藏进间接调用表。",
        "3. 对芯片 transfer 和 init 按外设拆分。保留每一条 MMIO 顺序、超时和回收动作，按芯片分别验证。内部回环不能替代外部波形。",
        "4. Shell_Execute 位于应用侧 SDK。拆出命令解析后重跑 145 条串口请求和权限拒绝，另测非特权下的栈使用。工具层按配置、编译和制品核验分别做差分，不能折算为运行时代码。",
        "### 审核边界",
        "静态检查采用[移植源码套件](../PORT_STATIC.md)，独立于实板和 Lean。CPU 代理执行与真实板卡另行报告。还需要逐项审查指针有效期、独占借用、跨异常同步、栈与浮点帧、缓存及屏障，完成当前版本的决策与条件覆盖。旧 A26 的覆盖率不能外推。此次未为降低数字而改变已实测的执行路径。",
        "在已安装 [Python 解析器依赖](../../tests/assurance/requirements.txt) 的环境运行 `python tests/acceptance/source_inventory.py`。扫描结果与保存文件逐字节比较。"]
    return "\n\n".join(lines) + "\n"

def host_page(pack, latest, editor):
    attempts = {k: [] for k in latest}
    for session in pack["host"]["sessions"]:
        for row in session["checks"]:
            attempts[row["command"]].append((session["git"], row))
    counts = Counter(r["status"] for values in attempts.values() for _, r in values)
    rows = []
    for cmd, ident in HOST_IDS.items():
        row = latest[cmd]
        rev = next(g for g, r in attempts[cmd] if r == row)
        duration = (replay.utc(row["ended"]) - replay.utc(row["started"])).total_seconds()
        code = "`" + cmd + "`"
        if cmd.split()[0].endswith(".py"):
            code = f"[{code}](../../{cmd.split()[0]})"
        rows.append([f'<a id="{ident.lower()}"></a>{ident}', GROUPS[row["group"]], code,
                     row["status"], len(attempts[cmd]), f"{duration:.0f}", "`" + rev[:10] + "`"])
    cargo = latest[host.GROUPS["rust"][0]]["rust_tests"]
    models = pack["meter_model"], pack["calendar_model"], pack["dma_model"], pack["ram_model"]
    lean_time = sum((replay.utc(latest[c]["ended"]) - replay.utc(latest[c]["started"])).total_seconds()
                    for c in host.GROUPS["models"])
    native, vs = editor["windows"]["native"], editor["windows"]["vscode"]
    initial = [
        ("check-port-sources", "把新填充段并入 IRQ 尾部，独立核对汇编函数边界及实现。"),
        ("port_static", "同一静态判据在反例套件中提前中断。修正后重跑。"),
        ("bench_runs", "合成轨迹和监督记录的注入时刻不同。修正配对并增加错开一拍的反例。"),
        ("job_sampling", "旧测试访问 SSJ1 不存在的字段。改用原格式的两个布尔值，补充冲突和错误类型反例。"),
    ]
    problems = []
    for code, reason in initial:
        failures = [(g, v) for history in attempts.values() for g, v in history
                    if v["status"] == "FAIL" and Path(v["command"].split()[0]).stem == code]
        require(failures, "missing failure " + code)
        for revision, v in failures:
            key = v["command"]
            problems.append([HOST_IDS[key], "`" + revision[:10] + "`", "FAIL", reason, latest[key]["status"]])
    require(len(problems) == counts["FAIL"], "unexplained host failure")
    lines = [
        "# 主机、仿真与模型检查",
        "[验收导航](README.md) · [完整清单与输出摘要](" + VAL + "host.json) · [复查操作](../../tests/acceptance/README.md)",
        f"共有 {sum(counts.values())} 次命令执行，{counts['PASS']} 次 PASS，{counts['FAIL']} 次 FAIL。每条命令选开始时间最晚的一次，{len(rows)} 个不同检查的当前统计为 {short_status(Counter(v['status'] for v in latest.values()))}。无实物探针操作。",
        f"工作区 Rust 测试 {cargo['passed']} 项通过、{cargo['failed']} 项失败、{cargo['ignored']} 项忽略。Clippy 使用所有工作区成员、target 类型和功能，警告作为错误处理。平台专项本轮限 Cortex-M。移植静态套件分析了 {pack['check-port-sources']['checks']['syntax']['evidence']['rust_files']} 份 Rust 文件。类型、链接与反例的范围见[移植自检](../PORT_STATIC.md)。",
        "## 历次失败",
        md_table(["检查", "开始时修订", "原结果", "原因及处置", "复测"], problems),
        "表中四次为本次批量主机检查的命令失败。先前 UI 导航超时、严格路径比较、实板失败和读回异常另列，不纳入命令成功计数。",
        "## 模型与实现",
        f"本机有缓存。此次 `lake build` 与四项对照共约 {lean_time:.0f} 秒，使用 {models[3]['lean']} 和 {models[3]['rust']}。时间是本次主机运行记录，不代表从零安装或每个 Protected 工程的生成耗时。",
        md_table(["模型", "对照对象", "本次输入和结果", "证明或测试的界限"], [
            [f"[计费]({VAL}meter_model.json)", "Meter 与计时状态机", f"{models[0]['rows']} 步一致", "授权、切换、补充。未覆盖实际硬件中断传播"],
            [f"[日历]({VAL}calendar_model.json)", "Wall、Meter、Schedule", f"{models[1]['rows']} 步 × {len(models[1]['fields'])} 字段一致", "补推进和中间事件。不能观察漏一整圈"],
            [f"[DMA]({VAL}dma_model.json)", "所有权、通知、代数与 ARM 调用位置", f"{sum(models[2]['sequences'].values())} 序列，{models[2]['rows']} 步 × {len(models[2]['fields'])} 字段一致", "UART TX 受限模型。硬件静止需另核对"],
            [f"[RAM]({VAL}ram_model.json)", "Rust 栈与前缀区间", f"M4、M7 各 {models[3]['rows']} 步，接受 {models[3]['accepted']}，拒绝 {models[3]['rejected']}", "区间覆盖及无越界前提。汇编另用 CPU 代理执行"],
        ]),
        "Lean 证明针对定义和假设。对照执行是有限数据差分。静态 ABI 检查、CPU 代理和实板采样分别缩小与实现之间的差距。机器码端到端对应仍为 UNKNOWN。[计费](../TIME_PROTECTION.md) · [DMA](../DMA_MODEL.md) · [RAM](../RAM_RESTART.md) · [增量](../INCREMENTAL.md)",
        "## 编辑器与开发流程",
        f"[编辑器记录]({VAL}editor.json)包含 29 条浏览器结果、WebView2 {native['version']} 原生自检中的 {len(native['checked'])} 个动作、VS Code {vs['version']} 的独立安装与 {vs['commands']} 个命令注册检查。覆盖受限工作区、离线提示、草稿、蓝色深浅主题、中英文、配置、构建、核对与过期状态。没有在界面中执行烧录。",
        "早先一次浏览器测试在 8 秒内未看到 TOML 页面，保留为 FAIL。后续 29 条均通过。未证明该超时永远不会重现。原生检查与扩展的当次摘要单列，重打包后的二进制应另做冒烟测试。",
        "## 命令明细",
        "秒数按进程起止 UTC 秒计算。0 表示不足记录精度。修订列是相应批次开始时的工作树提交，脚本和输出摘要见完整清单。Python 文件需由 Python 运行，Lake 在 proof 目录执行，详细环境和参数以检查脚本为准。",
        md_table(["编号", "类别", "命令", "最近结果", "次数", "秒", "批次修订"], rows)]
    return "\n\n".join(lines) + "\n"


def trace_page(board):
    import trace_certificates as tc
    record = read("trace_certificates")
    original = {}
    for key in tc.KEYS:
        kind, stage = board.matches[key]
        require(kind == "same_inputs", "trace requires the original inputs " + key)
        sample = board.records[stage, key]
        original[key] = stage, sample["program"]["elf"], sample["observation"]["trace"]
    totals = tc.review(record, original)
    entries = []
    for name in tc.KEYS:
        row = record["runs"][name]
        entries.append(["`" + name + "`", f"[{row['stage']}](../../tests/acceptance/checkpoints/{row['stage']}.json)",
                        row["rows"], row["thread_periods"], row["terms"] - row["thread_periods"],
                        row["charged_counts"], row["excess"], row["status"]])
    sections = [
        "# 用 Lean 核对已采集的计费区间",
        "[保护矩阵](PROTECTION.md#p16) · [实测时序](TIMING.md) · [归档结果](" + VAL + "trace_certificates.json) · [定理](../../tests/acceptance/SSTrace.lean) · [生成与复核](../../tests/acceptance/trace_certificates.py)",
        f"三板共 {totals['traces']} 组 SSBT1 轨迹，每组 512 段，合计 {totals['rows']} 段。每段分别投影到一个线程和一个应用。共有 {totals['threads']} 个非空线程周期、{totals['proofs'] - totals['threads']} 个非空应用周期，逐个检查，含最后一个可能尚未完成的周期。",
        md_table(["工况", "来源", "区间", "线程周期", "应用周期", "计费总数", "样本超额", "核对"], entries),
        "计费总数按线程汇总，与应用汇总相等。两者不能相加。单位为相应板卡的 TIM5 计数。0 表示该组有限观察未出现超过可用授权的结算。",
        "## 结论如何得到",
        "1. 先回放原有断言，核对版本、配置、完整 ELF、原始轨迹、窗口所有者、帧号和事件。选用输入完全一致的 12 份轨迹。原反例和失败继续保留。",
        "2. Python 读取受测配置，将同一补充周期内属于同一账户的记录按原顺序分组。这里要求周期同步、每组从该周期的第一笔观察开始。最后未完成的周期只对已观察前缀下结论。独立复算两级开销总和、每次授权的最小值、按模计数和观测峰值。",
        "3. Lean 对每个投影重新按 32 位计数差计算。检查每笔授权为正、未超过对应账户余额、到期位正确、余数一致，以及每次结算未超过授权和给定余量之和。使用原 [SSMeter](../../proof/SSMeter.lean) 的 `guarded`、`intervalBound`、`intervalCounts`、`intervalDebit` 与 `peakBound` 导出该组实际扣费、计数和剩余值。每组的总扣费不超过该周期预算加一次余量。",
        "4. 运行 Lean 4.19.0，以 `decide +kernel` 对具体字面值求证，逐个检查 `#print axioms` 输出为 `propext` 和 `Quot.sound`。另有一次人为构造的跨圈正常轨迹和 15 个错误输入反例。本次归档只保存源摘要、输入、输出与数量，完整证明源可由原始记录再生成。",
        "## 不可外推的部分",
        "本次余量取对应样本中的最大超额。它是已记录序列的量，不是事先给出的硬件上界。quota 还须单独满足小于半个 tick 的实验门槛。其他三类的这些样本在余额耗尽前已经结算。条件定理适用于任意满足前提的输入，证明没有约束未来中断响应。",
        "采集完整性、调试器、调用时刻、线程归属、输入分组、计数器没有整圈丢失和时钟连续性仍有外部假设。未证明无遗漏的机器码路径，也没有从核对中获得物理 WCET、供应下界或任意线程截止保证。",
        "## 复现",
        "```powershell\n# 只重建证明输入，核对存档，未执行 Lean\npython tests/acceptance/trace_certificates.py --check\n# 实际重新编译模型并逐组运行 Lean，临时目录随进程结束释放\npython tests/acceptance/trace_certificates.py\n# 可选，输出到一个新的目录供逐项审查\npython tests/acceptance/trace_certificates.py --work target/trace-review\n```",
    ]
    return "\n\n".join(sections) + "\n"


def collect():
    pack = host.read_pack()
    latest = host.check_pack(pack)
    application_suite.verify(read("applications"), pack["STM32"])
    editor, inv = read("editor"), read("source_review")
    inspect_editor(editor)
    over = inspect_source(inv)
    data, index, rebuilt = read("firmware"), read("commands"), read("rebuild")
    relocate.check_rebuild(data, index, rebuilt)
    require(set(rebuilt["runs"]) == {"f407ve-compact", "g474rc-compact", "f407ve-latency", "g474rc-latency",
                                     "h743zi-services", "f407ve-lifecycle", "g474rc-records", "h743zi-dma_recovery"},
            "moved rebuild coverage changed")
    board = Evidence(data, baseline.reference())
    selected = {r["example"]: r for r in pack["STM32"] if r["output"] == "build"}
    extras = {
        "editor": editor["windows"]["status"], "apps": "PASS", "move": "PASS",
        "raw": "FAIL" if any(r["classification"] != "identical" for r in rebuilt["runs"].values()) else "PASS",
        "source": "FAIL" if any(inv["layers"][k]["above"] for k in COMMON) else "PASS",
        "limit": "FAIL" if over else "PASS", "archive": pack["replay"]["replay"],
        "ports": pack["check-port-sources"]["status"],
    }
    functions, protection = [assess(groups, board, latest, HOST_IDS, selected, extras)
                             for groups in (FUNCTIONS, PROTECTION)]
    files = {v[0] + ".md": board.board(b) for b, v in BOARDS.items()}
    files.update({"TIMING.md": board.timing(), "TRACE.md": trace_page(board), "HOST.md": host_page(pack, latest, editor),
                  "TEMPLATES.md": templates(pack), "SOURCE.md": source_report(inv, over),
                  "FUNCTIONS.md": render(functions, "第一类 · 操作系统功能"),
                  "PROTECTION.md": render(protection, "第二类 · 操作系统保护")})
    files["COVERAGE.md"] = coverage_report.scope(read("coverage_c"))
    files["COVERAGE.md"] += coverage_report.kernel_scope(read("coverage_kernel"), read("condition_guards"))
    refs = read("protected_elf")
    files["OBJECTS.md"] = objects_report.objects(refs, board)
    files["IRQ.md"] = prefix_report.render(read("irq_prefix"), refs)
    files["PIPELINE.md"] = pipeline_report.render(read("pipeline"))
    files["MINIMAL.md"] = minimal_report.render(read("minimal"))
    files["COMPLEXITY.md"] = complexity_report.render(read("config_complexity"), board)
    files["index.html"] = viewer.render(functions, protection, board, HOST_IDS)
    return files, functions, protection, board


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="compare files in place")
    ap.add_argument("--folder", type=Path, default=DEST)
    args = ap.parse_args()
    if not __debug__:
        ap.error("enable assertions")
    pages, functions, protection, board = collect()
    if not args.check:
        args.folder.mkdir(exist_ok=True, parents=True)
    for name, body in pages.items():
        path = args.folder / name
        if args.check:
            require(path.read_bytes() == body.encode(), "report changed " + name)
        else:
            path.write_text(body, encoding="utf8", newline="\n")
    for name, rows in (("functions", functions), ("protection", protection)):
        print(name, short_status(Counter(r["status"] for r in rows)))
    print("Checked" if args.check else "Generated", len(pages), "files,", dict(board.stats), "no board access")


if __name__ == "__main__":
    main()
