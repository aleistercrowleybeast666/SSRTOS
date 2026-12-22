"""Five independent scopes. The previous grade is never a default for a new image."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import argparse
import json
import re

import relocate
from matrices import group_status
from replay import require

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs/acceptance"
HERE = Path(__file__).parent
OUTPUT = DOC / "MATRIX.md"
CURRENT = HERE / "validation/current.json"
PIN = "7505178dc755afb10785fd142315b3118810f5bd"
TITLES = {
    "A": "OS 功能",
    "B": "OS 自身保护",
    "C": "性能、时序与稳定性",
    "D": "工程质量、复用及可复现性",
    "E": "部署与整机",
}
SCOPE = {
    "A": "按声明的平台、模式和可选能力检查驱动功能。仅明确声明外部通信或实卡时才要求实际对端或介质。",
    "B": "Protected 在 A 之外还需满足对应的隔离与恢复契约。必要能力缺失必须明确拒绝。",
    "C": "只有在工程声明相关指标时才按其约定验收。采样、估计、条件上界和严格上界分开。",
    "D": "按声明检查质量、工程评估和复用资料。Protected 现有配置证明与静态、增量和制品检查由 B 强制执行。",
    "E": "产品团队负责设备、环境、应用、整机和认证。这里不对具体产品判为通过。",
}
ARCHIVE = {
    "F": ("FUNCTIONS", 49, "1838bf3de3811b95a4ca30affb786f4aadb8910a4e5d4a554f6c22ec4e172a4a"),
    "P": ("PROTECTION", 45, "fad09832d64145b9f925ca9b9e3958eae9b7e1427840c122e0a88fc4c9f2b022"),
}
# A pair of source rows can map to one test. F44 has no current grade of its own.
RULES = {
    "F20": [("A20", "GPIO 路由、端点授权及同步寄存器操作")],
    "F21": [("A21", "SPI 连续事务和 I²C 组合事务的接口、控制器与异常处理")],
    "F22": [("A22a", "F407 I²C2 屏幕地址、指令与数据应答及总线释放"),
            ("A22b", "H743 板载 QUADSPI 间接单线访问、识别与读回"),
            ("A22c", "可选实物对端，通用 SPI 与 I²C 组合读写")],
    "F23": [("A23", "片内 UART 发送完成、接收状态和授权处理")],
    "F25": [("A25", "片内 ADC 采样、超时及权限，不评价模拟精度")],
    "F26": [("A26", "片内定时器计数、比较、更新和控制接口")],
    "F27": [("A27", "bxCAN 和 FDCAN 静默内部回环")],
    "F28": [("A28", "可选实物对端，外部串口与 CAN 帧交换")],
    "F29": [("A29", "SD 只读路径的独占、块范围、链接与仿真拒绝，未接卡")],
    "F30": [("A30", "可选实物介质，外接 SD 卡识别和只读访问")],
    "F44": [],
    "F45": [("D01", "跨目录等价构建，比较有效输入、命令顺序、工具链、资源和 ELF")],
    "F46": [("D02", "公共内核和移植的类型、依赖、汇编及链接检查")],
    "P07": [("E01", "应用内部错误与算法正确性")],
    "P11": [("B11", "H743 公用 TX DMA 驱动的缓存行交接与清理"),
            ("B49", "H743 开启 D-cache 时 Protected 在途 DMA 撤销与跨代恢复")],
    "P13": [
        ("B13a", "USART2 TX DMA 取消、排空、超时隔离与跨代复用"),
        ("B13b", "SPI 和 I²C 分步事务取消、释放总线和重新授权"),
        ("B13c", "串口收发、接收中断与旧缓冲清理"),
        ("B13d", "ADC 撤销归属、超时票据和旧转换排空，排空前禁止复用"),
        ("B13e", "独占内部比较器的停用、事件清理与应用重启，禁用中断和输出"),
        ("B13f", "同步 GPIO 写、停止时取消调度资格，换代不隐式改写锁存"),
        ("B13g", "独占 bxCAN 和 FDCAN 静默回环的停用、队列清理及换代"),
        ("B13h", "Protected 原生 SDIO、SDMMC1 与 QUADSPI 的所有者、范围、分步 I/O、撤销、隔离及故障恢复（历史 P13 禁用策略见 STORAGE.md）"),
        ("E02", "未知外设、外部不可逆副作用、引脚电平、波形、模拟精度与板级安全状态")],
    "P14": [("E03", "第三方特权扩展及新增可信边界")],
    "P20": [("B20", "静态时钟限制与计数可表示性")],
    "P35": [("B35", "Protected 既有配置与 Lean 回归、O0、禁 LTO、影响分析及制品核查")],
    "P24": [("C01", "预算耗尽至结算的实测超额"), ("C02", "声明条件下用户执行不超过 T + Δ 的严格数值界")],
    "P25": [("C03", "八项实时性测量的覆盖范围"), ("C04", "八项时间指标的严格物理上界与 CPU 供应下界证明")],
    "P26": [("C05", "声明干扰和执行成本下的条件实时分析")],
    "P33": [("C06", "长时进展与 H743 历史计数回退")],
    "P36": [("D03", "模型与真实实现的差分检查")],
    "P41": [("D04", "Lean 模型到 Rust、汇编及最终机器码的端到端细化证明")],
    "P42": [("D05", "公共源码复杂度和复核范围")],
    "P43": [("D06", "移植与 SDK 超限函数和影响清单，保留参考值 15")],
    "P44": [("D07", "基础构建、类型、格式与静态质量检查"),
            ("D08", "独立审核、MC/DC 和工具链来源保证"), ("E04", "认证与工具资格")],
    "P45": [("E05", "应用 WCET、整机时限、环境适应性和系统认证")],
}
NEW = {
    "A50": "平台插件、能力发现与芯片差异诊断",
    "A51": "静态时钟树、定时器频率及启动读回",
    "A52": "同一应用源文件在三板配置间切换",
    "A53": "异步存储请求、容量、超时与唯一所有者",
    "A54": "日志、故障记录与实验数据的背压和独立容量",
    "A55": "IOC 再导入与人工修改冲突处理",
    "A56": "明确选择的 HAL / LL 组件与保留资源",
    "A57": "实际文件编辑和构建诊断",
    "A58": "H743 受控两扇区 littlefs 创建、复位后挂载和清理",
    "B46": "预算时钟与 CPU 异频、时钟不符拒绝和专用资源互斥",
    "B47": "混合实时性类别保留预算、静态资源、权限与故障边界",
    "B48": "服务设备独占、授权和跨应用请求边界",
    "C07": "可选的 G474 物理时间上界研究，含处理器、存储器、总线和干扰建模",
    "C08": "H743 性能采样与缓存影响",
    "C09": "F407 ADC 不停核观测与历史异常跟踪",
    "C10": "相同负载的资源和时序差异",
    "C11": "系统调用、IRQ、阻塞和调度开销的测量条件与结果",
    "C12": "对已承诺的时限、预算或服务供应逐项核查条件和余量",
    "C13": "同制品短时连续性和非停核进展，单独检查观察间隔与计数回退",
    "D09": "软件需求、架构、实现、用例和结果双向追踪",
    "D10": "缺陷状态、影响、根因、处置和复验记录",
    "D11": "已测范围、未覆盖路径及测试适用性",
    "D12": "工具身份、有效输入、配置管理与 ELF、HEX、BIN 对应关系",
    "D13": "参考平台限制、变更影响及第三方复用说明",
}
# Stable cross-references, outside all engineering acceptance totals.
EXTENSIONS = {"C02", "C04", "C07", "D04"}
REVIEWED_SCOPE = frozenset("A17 A36 A49 B40 E01 E02 E03 E04 E05".split())
APPLICABILITY = HERE / "applicability.json"
FROZEN = ("core/", "kernel/", "comm/", "proof/", "arch/arm/entry.S", "arch/arm/entry_v6m.S",
          "arch/arm/mpu.rs", "arch/arm/frame.rs", "arch/arm/ipc.rs", "arch/arm/blocks.rs",
          "arch/arm/syscalls.S")


def checksum(path):
    return sha256(path.read_bytes()).hexdigest()


def historical():
    rows = {}
    for prefix, (name, number, pinned) in ARCHIVE.items():
        source = DOC / (name + ".md")
        require(checksum(source) == pinned, "original matrix changed " + name)
        for line in source.read_text(encoding="utf8").splitlines():
            if '<a id="' not in line:
                continue
            cols = line.split("|")
            key, label = cols[1].split("**")[1:]
            require(key not in rows, "duplicate previous criterion")
            rows[key] = (label.strip(), cols[-3].strip().strip("*"), name)
        require({k for k in rows if k[0] == prefix} == {f"{prefix}{i:02}" for i in range(1, number + 1)},
                "missing prior criterion")
    require(rows["F44"][1] == rows["P43"][1] == "FAIL", "lost negative results")
    return rows


def catalogue(prior):
    rows = {}
    for key, (label, _, _) in prior.items():
        default = ("A" if key[0] == "F" else "B") + key[1:]
        for ident, text in RULES.get(key, [(default, label)]):
            require(ident not in rows, "duplicate mapping")
            rows[ident] = (text, [key] if key != "F45" else ["F44", "F45"])
    for ident, label in NEW.items():
        require(ident not in rows, "duplicate addition")
        rows[ident] = (label, [])
    require(set(prior) == {k for _, aliases in rows.values() for k in aliases}, "incomplete crosswalk")
    return rows


def freeze():
    require(checksum(relocate.baseline.DEFAULT) ==
            "a024a1277cec676a4837cef247fc1836ae18779ad94d0bd1be5762a224a51c84", "changed legacy SDK index")
    sdk = json.loads(relocate.baseline.DEFAULT.read_bytes())["sdk"]
    watched = {k: v for k, v in sdk.items() if k.startswith(FROZEN)}
    require(all(any(k.startswith(p) for k in watched) for p in FROZEN), "incomplete freeze record")
    for key, digest in watched.items():
        raw = (ROOT / key).read_bytes()
        if key == "arch/arm/entry.S":
            # Only vector-table selection may be supplied by the platform.
            # No instruction in Reset, handlers or context switch is normalized.
            vectors, body = raw.split(b".section .text.Reset_Handler", 1)
            raw = vectors.replace(b".rept SS_BUDGET_IRQ\n", b".rept 50\n").replace(
                b".rept (SS_IRQ_COUNT - SS_BUDGET_IRQ - 1)", b".rept (SS_IRQ_COUNT - 51)")
            raw += b".section .text.Reset_Handler" + body
        require(sha256(raw).hexdigest() == digest, "frozen source mismatch " + key)
    return len(watched)



def tree_id(base, roots, files=None):
    """Fingerprint relevant files without relying on a Git checkout in a delivered SDK."""
    files = {} if files is None else files
    record = {}
    for entry in sorted(set(roots)):
        if entry in files:
            record.update(files[entry])
            continue
        selected = {}
        path = base / entry
        require(path.resolve().is_relative_to(base.resolve()) and path.exists(), "invalid path " + entry)
        if path.is_file():
            selected[entry] = checksum(path)
            files[entry] = selected
            record.update(selected)
            continue
        for item in path.rglob("*"):
            rel = item.relative_to(base)
            if any(x in rel.parts for x in (".ss", ".lake", "node_modules", "__pycache__", "out", "target")):
                continue
            if item.is_file() and item.suffix not in (".pyc", ".log", ".md"):
                require(item.resolve().is_relative_to(base.resolve()), "redirected input")
                selected[rel.as_posix()] = checksum(item)
        files[entry] = selected
        record.update(selected)
    require(record, "no scoped inputs")
    return relocate.identity(record)


def exclusions(policy):
    """N/A is conditional. New claims and unreviewed changes reopen a row without granting credit."""
    require(set(policy) == REVIEWED_SCOPE, "review all scope exceptions")
    excluded, cached = set(), {}
    for key, rule in policy.items():
        require(set(rule) == {"watch", "reviewed", "basis", "declared"} and type(rule["declared"]) is bool
                and re.fullmatch("[a-f0-9]{64}", rule["reviewed"]) and rule["watch"]
                and rule["basis"] in {"unavailable", "denied", "integrator"}
                and (rule["basis"] == "integrator") == key.startswith("E"), "invalid exception " + key)
        if rule["declared"]:
            continue
        try:
            if tree_id(ROOT, rule["watch"], cached) == rule["reviewed"]:
                excluded.add(key)
        except (OSError, ValueError):
            pass  # Missing input is not evidence for retaining N/A.
    return frozenset(excluded)


NA = exclusions(json.loads(APPLICABILITY.read_bytes()))


def evaluate(rows, data, selected=None):
    """Full audit is strict. A scoped decision only consumes evidence used by its claims."""
    require(data["base"] == PIN and data["schema"] == 1, "wrong starting point")
    seen, results, indexes, files = set(), defaultdict(list), {}, {}
    for previous in data.get("superseded", []) if selected is None else ():
        old = previous["original"]
        source = ROOT / old["record"]
        require(previous["reason"].strip() and old["id"] not in seen and source.is_file()
                and source.resolve().is_relative_to(ROOT) and checksum(source) == old["sha256"]
                and re.fullmatch(r"[0-9a-f]{64}", old["input_id"]), "invalid superseded record")
        seen.add(old["id"])
    for test in data["checks"]:
        if selected is not None and selected.isdisjoint(test["claims"]):
            continue
        ident = test["id"]
        require(re.fullmatch("[a-z][a-z0-9-]+", ident) and ident not in seen and test["scope"].strip(),
                "invalid evidence key")
        seen.add(ident)
        require(test["status"] in {"FAIL", "PASS", "UNKNOWN"} and test["claims"]
                and len(test["claims"]) == len(set(test["claims"])), "invalid test")
        source = ROOT / test["record"]
        try:
            require(source.resolve().is_relative_to(ROOT) and source.is_file() and checksum(source) == test["sha256"],
                    "missing or changed record " + ident)
            domains = tuple(test["inputs"])
            if domains not in indexes:
                indexes[domains] = tree_id(ROOT, domains, files)
            status = test["status"] if indexes[domains] == test["input_id"] else "UNKNOWN"
        except (OSError, ValueError):
            if selected is None:
                raise
            status = "UNKNOWN"
        for claim in test["claims"]:
            require(claim in rows and claim not in NA, "out of scope " + claim)
            results[claim].append((ident, status))
    return results


def outcome(key, results):
    if key in NA:
        return "N/A"
    return group_status([value for _, value in results.get(key, ())] or ["UNKNOWN"])


# Mandatory checks for the shared reference core. Neither optional peripherals
# nor a private application's deadlines can be inferred from a source tree.
COMMON = frozenset("""
A01 A02 A03 A04 A05 A06 A07 A09 A10 A11 A12 A13 A14 A15 A16 A18 A33 A34 A37 A42 A43
A50 A51
""".split())
PROTECTION = frozenset("""
B01 B02 B03 B04 B05 B06 B08 B09 B15 B16 B17 B18 B19 B20 B22 B23 B27 B28 B29 B30
B31 B32 B34 B35 B37 B38 B39 B46 B47
""".split())
# Applying a board contract must include the corresponding recovery and
# ownership checks. External, one-way effects belong to the integrator.
PERIPHERALS = {
    "A20": "B13f", "A21": "B12 B13b B21",
    "A22c": "B12 B13b B21", "A23": "B13c",
    "A24": "B10 B11 B13a", "A25": "B13d B21", "A26": "B13e",
    "A27": "B13g", "A28": "B13c B13g",
    "A29": "B13h B48 A53", "A30": "A29 B13h B48 A53", "B13h": "B48 A53",
    "A52": "A53 A54 B48", "A53": "B48", "A54": "B48", "B49": "A24 B10 B11 B13a",
}
# Direct HAL, board-specific Standard demos and the historical littlefs run must
# never be presented as Protected features through an A-row selection.
STANDARD_ONLY = {"A08", "A22a", "A22b", "A47", "A56", "A58", "C08", "C10", "C13"}
PROTECTED_ONLY = {"A52", "C01"}


def selection(mode, extra, rows):
    require(mode in ("Standard", "Protected"), "unknown runtime mode")
    selected = set(COMMON)
    if mode == "Protected":
        selected.update(PROTECTION)
    for k in extra:
        require(k in rows and k not in NA, "unavailable requirement " + k)
        require(k not in EXTENSIONS, "research is tracked separately " + k)
        require(mode == "Protected" or (k[0] != "B" and k not in PROTECTED_ONLY), "requires Protected " + k)
        require(mode == "Standard" or k not in STANDARD_ONLY, "Standard reference only " + k)
        selected.add(k)
        if mode == "Protected":
            selected.update(PERIPHERALS.get(k, "").split())
    require(selected <= rows.keys() and not selected & (EXTENSIONS | NA), "incorrect assessment scope")
    return selected


def assess(mode, extra, rows, results):
    """Check evidence for a declared reference scope. Never authorizes deployment."""
    selected = selection(mode, extra, rows)
    grades = {k: outcome(k, results) for k in sorted(selected)}
    return {"mode": mode, "scope": "reference-core-and-selected-checks", "criteria": grades,
            "result": group_status(list(grades.values())),
            "unresolved": [k for k, grade in grades.items() if grade != "PASS"]}


def scoped(mode, extra, rows, data):
    selected = selection(mode, extra, rows)
    results = evaluate(rows, data, selected)
    # A decision must not silently improve if a record (in particular a failure)
    # is removed from the evidence index. Compare only the declared rows.
    lines = OUTPUT.read_text("utf8").splitlines()
    for key in sorted(selected):
        expected = [s for s in lines if s.startswith(f'| <a id="{key.lower()}"></a>{key} | ')]
        actual = [name for name, _ in results.get(key, [])]
        if (len(expected) != 1 or re.findall(r"\]\(#run-([a-z0-9-]+)\)", expected[0]) != actual or
                (outcome(key, results) == "PASS" and "| **PASS** |" not in expected[0])):
            results[key].append(("matrix", "UNKNOWN"))
    report = assess(mode, extra, rows, results)
    report["evidence_issues"] = {k: [name for name, grade in results.get(k, ()) if grade != "PASS"]
                                 for k in report["unresolved"]}
    return report


def exercise(rows):
    """Synthetic verdicts exercise the decision policy, never populate the matrix."""
    passed = {k: [("sample", "PASS")] for k in rows}
    for mode in ("Standard", "Protected"):
        for value in ("FAIL", "UNKNOWN"):
            extra = {k: [("sample", value)] for k in EXTENSIONS}
            require(assess(mode, [], rows, {**passed, **extra})["result"] == "PASS", "research blocked release")
            for key in ("A01", "D12", "C12", *(() if mode == "Standard" else ("B35", "B46", "B13a"))):
                test = {**passed, key: [("sample", value)]}
                decision = assess(mode, ["C12", "A24", "D12"], rows, test)
                require(decision["result"] == value and decision["unresolved"] == [key], "lost " + key)
    for mode, key in (("Protected", "A22b"), ("Standard", "B13h"), ("Standard", "B35"),
                      ("Standard", "C04"), ("Standard", "A52"), ("Protected", "A47"), ("Standard", "A00"),
                      *(("Protected", k) for k in NA)):
        try:
            assess(mode, [key], rows, passed)
        except ValueError:
            continue
        raise ValueError("wrong scope accepted " + key)
    for external in ("A22c", "A28", "A30"):
        mode = "Standard" if external == "A30" else "Protected"
        missing = {**passed, external: [("no endpoint", "UNKNOWN")]}
        require(assess(mode, [], rows, missing)["result"] == "PASS" and
                assess(mode, [external], rows, missing)["unresolved"] == [external],
                "external claim must be explicit " + external)
    for feature, contract in (("A20", "B13f"), ("A26", "B13e"), ("A27", "B13g"),
                              ("A29", "B13h"), ("A30", "B13h")):
        for failure in ("UNKNOWN", "FAIL"):
            missing = {**passed, contract: [("controller", failure)]}
            require(assess("Protected", [feature], rows, missing)["result"] == failure and
                    assess("Standard", [feature], rows, missing)["result"] == "PASS",
                    "lost mode-dependent revocation contract " + contract)
    cached = assess("Protected", ["B49"], rows, {**passed, "B13a": [("sample", "FAIL")]})
    require(cached["unresolved"] == ["B13a"] and "A24" in cached["criteria"], "cache option bypassed DMA checks")
    require(assess("Protected", [], rows, {})["result"] == "UNKNOWN", "empty results")
    require(assess("Standard", [], rows, {**passed, "B01": [("sample", "FAIL")]})["result"] == "PASS",
            "incorrect mode dependence")
    sample = {"id": "optional", "scope": "missing evidence", "record": "tests/acceptance/missing-evidence",
              "status": "PASS", "claims": ["C07"], "sha256": "0" * 64}
    data = {"base": PIN, "schema": 1, "checks": [sample]}
    required = selection("Protected", [], rows)
    require(not evaluate(rows, data, required), "optional record blocked product checks")
    sample["claims"] = ["B35"]
    require(outcome("B35", evaluate(rows, data, required)) == "UNKNOWN", "missing configuration proof")
    try:
        evaluate(rows, data)
    except ValueError:
        return
    raise ValueError("full audit accepted missing evidence")


def render(*, evaluated=None):
    prior = historical()
    rows = catalogue(prior)
    frozen = freeze()
    data = json.loads(CURRENT.read_bytes())
    runs = evaluate(rows, data) if evaluated is None else evaluated
    counts = Counter((key[0], outcome(key, runs)) for key in rows if key not in EXTENSIONS)
    lines = [
        "# SSRTOS 分范围验收",
        "",
        "[开发入口](../README.md) · [工程报告](ENGINEERING.md) · [双向追踪](TRACEABILITY.md) · [验收操作](../../tests/acceptance/README.md) · [当前检查索引](../../tests/acceptance/validation/current.json) · [原始矩阵](README.md)",
        "",
        f"从 `{PIN[:12]}` 开始。下表覆盖旧版 {len(prior)} 项和新增契约。冻结清单中 {frozen} 个内核、IPC、上下文、MPU 与 Lean 输入已逐文件比对。",
        "冻结比对只允许平台选择中断向量序号，异常和切换指令逐字节核对。当前列只认下表明确列出的范围。旧结论用于定位，不自动转给新固件。改动证据所依赖的输入后须重新检查，缺证记 UNKNOWN。已验证子集不能外推到其他配置。",
        "",
        "| 范围 | PASS | FAIL | UNKNOWN | N/A | 用途 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for section, title in TITLES.items():
        n = " | ".join(str(counts[section, value]) for value in ("PASS", "FAIL", "UNKNOWN", "N/A"))
        lines.append(f"| [{section} {title}](#{section.lower()}) | {n} | {SCOPE[section]} |")
    lines.extend(["", "常规版本满足所声明的 A 项，Protected 还必须满足相应的 B 项。对所选范围，任何 FAIL 均失败，必要项 UNKNOWN 不能通过。N/A 不计为通过，不按总分放行。",
                  "", "严格数学证明和完整处理器建模只列在[研究附录](#research)，不进入 A–E 的计数或普通版本判定。具体承诺的时限和隔离条件仍须核对，缺少足以支撑该承诺的证据时不能宣称通过。现有 Lean 配置回归属于 B35。",
                  "", "F44 的原始命令逐字节等同比较退役。D01 沿用 F45 的根目录替换，保留参数与链接顺序、输入与制品摘要。P13 逐设备列出义务。P24、P25 的机制见 B15–B23，测量见 C，严格证明另列。P33、P41、P43 与独立签审不作为普通构建条件。P44 的基础检查、独立审核和认证分列。",
                  "", "[N/A 复核与拒绝测试](ALPHA_BOUNDARY.md)按九项责任逐项留档。声明新增支持或受监控输入改变时，对应项重新进入评估，无有效证据记 UNKNOWN。",
                  "", "### 明确声明的检查范围", "",
                  "用 `scope.py --assess Standard` 核对本页所列的公共参考功能，Protected 在此基础上增加保护项。"
                  "只核对列出的证据，不能代替审核具体产品配置。附加能力和承诺用 `--include` 逐项列出，"
                  "例如 `--assess Protected --include A24 C12` 会同时检查 DMA 所有权和撤销，以及所承诺的时间条件。",
                  "片内接口按[外设功能和恢复契约](DEVICE_RECOVERY.md)验收。引脚电平、波形、模拟精度和外部负载安全归 E02。"
                  "A22c、A28、A30 仅用于额外声明实物通信或真实介质，不能用回环、寄存器模型或其他实例代替。"
                  "不声明这些链路时无需接设备。", "",
                  "Protected 原生卡和 NOR 必须选择 B13h。A29/A30 会自动带入 B13h、B48、A53。历史禁用记录只适用于旧版本。参见 [存储边界](../STORAGE.md)。",
                  "A24 的 Protected 实板证据以 D-cache 关闭为限。H743 启用 D-cache 后还须声明 B49，不能从共用驱动的 B11 直接推导。",
                  "", "- 公共参考功能 " + " ".join(sorted(COMMON)),
                  "- Protected 追加 " + " ".join(sorted(PROTECTION)),
                  "- 仅在 Standard 有对应参考记录或接口 " + " ".join(sorted(STANDARD_ONLY)),
                  "- 仅在 Protected 有对应参考记录或接口 " + " ".join(sorted(PROTECTED_ONLY)),
                  "- Protected 勾选设备或服务时追加 " + "，".join(k + " → " + v for k, v in PERIPHERALS.items()),
                  "", "## 当前适用证据", ""])
    if not data["checks"]:
        lines.append("当前正在建立新输入基线，尚未登记新版本通过项。")
    for test in data["checks"]:
        ident = test["id"]
        verdict = dict(runs[test["claims"][0]])[ident]
        label = verdict if verdict == test["status"] else f"{verdict}，输入已变，原记录 {test['status']}"
        lines.append(f'- <a id="run-{ident}"></a>[{ident}](../../{test["record"]}) · {label} · {test["scope"]}')
    if data.get("superseded"):
        lines += ["", "### 已替代的阶段记录", ""]
        for previous in data["superseded"]:
            test = previous["original"]
            lines.append(f'- [{test["id"]}](../../{test["record"]}) · 原判定 {test["status"]} · {previous["reason"]}')
    for section, title in [*TITLES.items(), ("research", "研究附录")]:
        appendix = section == "research"
        purpose = ("本附录沿用编号以保留原始映射。研究结论单独记录。UNKNOWN、FAIL 均不影响常规功能和保护机制验收。"
                   "实测最大值不得当作 WCET，已有模型不自动覆盖指令和硬件。"
                   if appendix else SCOPE[section])
        heading = title if appendix else f"{section} {title}"
        lines += ["", f'<a id="{section.lower()}"></a>', f"## {heading}", "", purpose, "",
                  "| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |", "| --- | --- | --- | --- | --- |"]
        for key, (name, aliases) in sorted(rows.items()):
            if (key in EXTENSIONS) != appendix or (not appendix and key[0] != section):
                continue
            old = " · ".join(f"[{k} {prior[k][1]}]({prior[k][2]}.md#{k.lower()})" for k in aliases)
            evidence = " · ".join(f"[{r}](#run-{r})" for r, _ in runs.get(key, ()))
            status = outcome(key, runs)
            why = "集成方" if section == "E" else "范围外" if status == "N/A" else "缺适用记录"
            lines.append(f'| <a id="{key.lower()}"></a>{key} | {name} | {old or "新增"} | **{status}** | {evidence or why} |')
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--assess", choices=["Standard", "Protected"], help="check the shared reference core")
    parser.add_argument("--include", nargs="+", help="additional declared criteria, e.g. A24 C12")
    parser.add_argument("--negative", action="store_true", help="exercise the decision policy offline")
    args = parser.parse_args()
    if args.include and not args.assess:
        parser.error("--include needs --assess")
    rows = catalogue(historical())
    if args.negative:
        exercise(rows)
    data = json.loads(CURRENT.read_bytes())
    if args.check or not args.assess:
        text = render(evaluated=evaluate(rows, data))
        if args.check:
            require(OUTPUT.read_bytes() == text.encode(), "stale matrix or evidence, see tests/acceptance/README.md")
        elif not args.negative:
            OUTPUT.write_text(text, encoding="utf8", newline="\n")
    if args.assess:
        freeze()
        try:
            report = scoped(args.assess, args.include or (), rows, data)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(report, sort_keys=True, ensure_ascii=False))
        if report["result"] != "PASS":
            raise SystemExit(1)
        return
    print("PASS 94 historical criteria mapped, no implicit transfer to new images")
    print("\n".join(x for x in text.splitlines() if x.startswith("| [")))


if __name__ == "__main__":
    main()
