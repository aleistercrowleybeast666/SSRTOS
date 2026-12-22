"""Source metrics for the firmware baseline. Independent of the immutable A26 reports."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
from importlib.metadata import version
import io
import json
from pathlib import Path
import sys

import baseline
from baseline import ROOT, replay, require

sys.path.insert(0, str(ROOT / "tests/assurance"))
import review

BASE = baseline.DEFAULT.parent
SCOPE = ("core/", "kernel/", "comm/", "app/", "dynamic/", "driver/", "service/", "arch/arm/",
         "platform/stm32/", "sdk/", "tools/cli/", "tools/config/", "tools/verify/",
         "arch/common/", "arch/riscv/", "arch/xtensa/", "platform/esp32/", "multicore/", "community/storage/")
SUMMARY = "source_review.json"
LIMIT = 15


def sha(blob):
    return sha256(blob).hexdigest()


def relevant(name):
    return (name.startswith(SCOPE) and name.endswith((".rs", ".c", ".s", ".S"))
            and "/tests/" not in name and not name.endswith(("/tests.rs", "_tests.rs", "/model.rs")))


def table(header, rows):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(sorted(rows))
    return output.getvalue().encode()


def examine(paths):
    functions, sites = [], []
    totals = Counter()
    for path in paths:
        layer = next(k.rstrip("/") for k in SCOPE if path.startswith(k))
        totals[layer] += 1
        if path.endswith((".s", ".S")):
            sites.append((layer, path, 1, "assembly-file"))
            continue
        if path.endswith(".h"):
            root = review.C.parse((ROOT / path).read_bytes()).root_node
            require(not root.has_error, "unparsed inline functions " + path)
        else:
            root = review.parse(path)
        for node in review.nodes(root):
            line = node.start_point.row + 1
            if node.type in review.FUNCTIONS:
                score = review.complexity(node)
                functions.append((layer, path, line, review.function_name(node), score, int(score > LIMIT)))
            if path.endswith(".rs") and (kind := review.rust_review(node)):
                sites.append((layer, path, line, kind))
    return functions, sites, totals


def scan(sdk=None):
    review.self_test()
    import revision
    source = dict(sdk) if sdk is not None else revision.current_sdk()
    for item in (ROOT / "community/storage").glob("*.c"):
        source[item.relative_to(ROOT).as_posix()] = sha(item.read_bytes())
    header = "community/storage/media_internal.h"
    source[header] = sha((ROOT / header).read_bytes())
    paths = sorted(name for name in source if relevant(name) or name == header)
    records = {k: source[k] for k in paths}
    for k in ("tests/acceptance/source_inventory.py", "tests/assurance/review.py", "tests/assurance/common.py"):
        records[k] = sha((ROOT / k).read_bytes())
    baseline.file_map(ROOT, records, "source inventory")
    functions, sites, totals = examine(paths)
    layers = {}
    for name, count in sorted(totals.items()):
        scores = [row for row in functions if row[0] == name]
        top = max(scores, key=lambda row: row[4], default=None)
        tags = Counter(row[3] for row in sites if row[0] == name)
        layers[name] = dict(files=count, functions=len(scores), sites=sum(tags.values()), tags=tags,
                            above=sum(r[5] for r in scores), maximum=top[4] if top else 0,
                            example=list(top[1:4]) if top else None)
    files = {"functions.csv": table(("layer", "source", "line", "function", "estimate", "above15"), functions),
             "unsafe_asm.csv": table(("layer", "source", "line", "kind"), sites)}
    summary = dict(schema="ssrtos-source-review-v2", sources=records, layers=layers, threshold=LIMIT,
                   tools={n: version(n) for n in ("tree-sitter", "tree-sitter-c", "tree-sitter-rust")},
                   reports={k: sha(v) for k, v in files.items()}, hardware="N/A", complete_review="UNKNOWN")
    summary["over_limit"] = [list(row[:5]) for row in sorted(functions) if row[5]]
    files[SUMMARY] = (json.dumps(summary, sort_keys=True, separators=(",", ":")) + "\n").encode()
    return files, summary


def quality(summary):
    import coverage_c
    import coverage_kernel
    import condition_guards

    c = replay.read(coverage_c.SAVED)
    coverage_c.validate(c)
    k = replay.read(coverage_kernel.SAVED)
    coverage_kernel.validate(k)
    notes = replay.read(BASE / "condition_guards.json")
    condition_guards.check(notes)
    layers = summary["layers"]
    text = [
        "# 工程覆盖与源码复核",
        "",
        "[工程验收](MATRIX.md) · [C 覆盖原始统计](../../tests/alpha/results/coverage.json) · "
        "[内核条件方向](../../tests/acceptance/validation/coverage_kernel.json) · "
        "[函数及审查摘要](../../tests/alpha/results/review.json)",
        "",
        "## 主机 C 程序",
        "",
        f"LLVM {c['tools']['clang']}，O0，分开构建。只对目标文件插桩，主机替身及同一可执行文件中的协作模块不进入分母。"
        "MC/DC 统计能独立改变所在决策结果的条件。分支计数排除编译器明示折叠的方向。"
        "结果按配置分别给出，不能跨行相加推导完整 SDK、Rust 或目标代码覆盖。",
        "",
        "| 测试 | 被测文件 | 函数 | 行 | 分支 | MC/DC | 未成对行列 |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for name, run in sorted(c["runs"].items()):
        source = run["source"]
        fields = []
        for metric in ("functions", "lines", "branches", "mcdc"):
            n, d = run["counts"][metric]
            fields.append(f"{n}/{d}" if d else "N/A")
        missed = "、".join(f"[{line},{col}](../../{source}#L{line})" for line, col in run["missed_pairs"])
        text.append(f"| [{name}](../../{run['harness']}) | [{Path(source).name}](../../{source}) | " +
                    " | ".join(fields) + f" | {missed or '—'} |")
    text += [
        "",
        "multi_worker 的两个测试程序链接同一个插桩目标文件，第二个程序为 "
        "[旧式同步接口回归](../../tests/host/service_io.c)。仅合并该同一目标的原始计数。"
        "multi_routes 用两个客户端和两个日志通道，另起进程分别注入取消及计数器饱和。"
        "SDIO、SDMMC1 与 QUADSPI 分列只读和可写配置。只读配置的写入能力是编译常量，无法进入已编程状态。"
        "第 35、88 行和卡轮询中第 181 行的未配对条件仍保留在各自分母中。"
        "仅读取时 WAIT 保持当前读状态，状态切换且继续 WAIT 的分支只在可写配置中观察到。"
        "单独的 storage 行只包含原接口测试，"
        "新增分步入口在 multi_worker 行重新统计。详见[复核清单](../ALPHA_REVIEW.md)。",
        "",
        "存储和诊断使用单槽替身注入端口错误、过期、无效长度与元数据、返回队列满及计数回绕。"
        "核对拒绝操作不改变文件、部分失败不返回数据、无效应答不覆写调用者输出、满队列只重发应答。"
        "这些测试不覆盖真实介质故障或调度器并发。双应用通信另见[三板示例](../../examples/multiboard_demo/system.toml)。",
        "",
        "## 内核方向与未覆盖部分",
        "",
        "冻结代码复用原 LLVM 条件方向记录，已重新核对受测代码、编译器记录、用例与未覆盖位置。"
        "另以稳定版 Rust 复跑边界和队列测试，不插桩，不增加历史覆盖分子。",
        "",
        "| 文件 | 已观察 / 源码方向 | 缺少方向与位置 |",
        "| --- | ---: | --- |",
    ]
    total = seen = 0
    for file, item in sorted(k["files"].items()):
        count = item["stages"][-1]
        n = item["sites"] * 2
        seen += count
        total += n
        missing = "、".join(f"[{line},{col} {value}](../../{file}#L{line})" for line, col, value in item["missed"])
        text.append(f"| [{Path(file).name}](../../{file}) | {count}/{n} | {missing or '—'} |")
    text += [
        "",
        f"共 {seen}/{total}。条件方向按源码位置合并泛型实例。"
        "[三个未覆盖方向的 Lean 条件说明](../../tests/acceptance/validation/condition_guards.json)"
        f"增加的测试覆盖计数为 {notes['coverage_credit']}。"
        "缺少完整 Rust MC/DC、最终指令覆盖、全部 ISR 嵌套、真实并发交错、外接链路和独立复核。"
        "不能由这些数据推出特定完整性等级。",
        "",
        "## 复杂度和需手工复核的位置",
        "",
        "圈复杂度反映控制流中相互独立的路径数。本表按语法树估算，在基础路径上计入分支、循环、"
        "短路条件和部分语言结构。仅用于确定审查优先级。统计源码条件编译分支的并集，"
        "不展开宏、不估算每个单独二进制。独立汇编文件按文件标记，未计入函数分母。"
        "审查点包括 unsafe、汇编宏、外部符号、可变静态项等。一处标记不等于一个缺陷或一次已完成的签审。",
        "",
        "| 层 | 文件 | 函数 | 超过 15 | 最高值与例子 | 审查点 |",
        "| --- | ---: | ---: | ---: | --- | ---: |",
    ]
    for layer, d in sorted(layers.items()):
        example = "—"
        if d["example"]:
            p, line, label = d["example"]
            example = f"{d['maximum']} [{label}](../../{p}#L{line})"
        text.append(f"| {layer} | {d['files']} | {d['functions']} | {d['above']} | {example} | {d['sites']} |")
    text += [
        "",
        "范围包括实际 SDK 输入内的 Rust、C、汇编实现及可选文件系统适配器的本地代码。"
        "排除显式测试模块、模型文件、一般声明头、外部库、示例、GUI 和生成代码。"
        "每条超过 15 的函数记录在摘要的 `over_limit` 中。"
        "针对 ARM 的系统调用分发、设备传输和 Shell 分发，按命令逐条复核调用者权限、长度、"
        "拒绝后的副作用、锁和清理，结合对应分支测试与最终链接布局。对长配置验证函数优先补拒绝反例。"
        "没有单纯为降低数字而改动稳定内核。",
        "",
        "## 复查",
        "",
        "`python tests/acceptance/source_inventory.py` 重算并比对摘要。"
        "加 `--write target/review-tables` 可在新目录展开函数表和审查点 CSV。"
        "`python tests/acceptance/coverage_c.py --check` 核对配置、原始计数和缺口。去掉选项会重跑仪器化测试。"
        "`python tests/acceptance/coverage_kernel.py --stable` 重跑主机用例。"
        "相关工具未做独立资格鉴定。"
    ]
    return "\n".join(text) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", type=Path, help="write new files in this directory, default checks saved tables")
    parser.add_argument("--save", type=Path, help="write compact review evidence to a new file")
    parser.add_argument("--report", action="store_true", help="regenerate the human-readable summary")
    opts = parser.parse_args()
    files, summary = scan()
    report = ROOT / "docs/acceptance/QUALITY.md"
    rendered = quality(summary)
    if opts.report:
        report.write_text(rendered, "utf8", newline="\n")
    elif not opts.write:
        require(report.read_text("utf8") == rendered, "stale quality report")
    if opts.write:
        opts.write.mkdir(exist_ok=True, parents=True)
        require(all(not (opts.write / k).exists() for k in files), "use a fresh output directory")
    for name, blob in files.items():
        if opts.write:
            with (opts.write / name).open("xb") as file:
                file.write(blob)
    if opts.save:
        with opts.save.open("xb") as f:
            f.write(files[SUMMARY])
    elif not opts.write:
        require((ROOT / "tests/alpha/results/review.json").read_bytes() == files[SUMMARY], "different source inventory")
    for name, record in summary["layers"].items():
        print(name, record["functions"], "functions,", record["above"], "over 15,", record["sites"],
              "manual review sites, peak", record["maximum"], (record["example"] or ["N/A"])[-1])


if __name__ == "__main__":
    main()
