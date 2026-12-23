"""Offline, scoped transition from the pre-Alpha matrix. No approval or hardware acquisition."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

import alpha_support as c
from alpha_support import require
import scope

BASE = "e711c767f10d07c6829f69abcbbd04e1bdc6c67f"
ORIGINAL = "f91e1136c62106c434a3786f57e1e38f9f4cf584ca42c244c25b9a37f6283f2b"
STUDY = c.RECORDS / "impact.json"
PIN = "873c647136a93aaf48d4ae60b84d15a946e1b65208b397a4f0a47ea280f20953"
PREFIX = "tests/alpha/"
POLICY = (PREFIX + "impact.py", PREFIX + "results/impact.json")


def result(key):
    return PREFIX + "results/" + key + ".json"


# A record family is a dependency of a claim, never a vote to override a failure.
# Paths in 'files' are relative to the repo. Other paths are relative to tests/alpha.
def family(records, runners, files=""):
    return [*[result(k) for k in records.split()], *[PREFIX + k for k in runners.split()], *files.split()]


DEPS = {
    "sdk": family("sdk-01-media sdk-02-pio sdk-03-bxcan", "alpha_support.py lineage.py", "tests/acceptance/revision.py"),
    "boards": family("rebuild retest rebuild31 retest31", "alpha_delta.py refresh.py retest.py delta31.py trial31.py retest31.py",
                     "tests/acceptance/board_delta.py tests/acceptance/physical.py"),
    "objects": family("objects", "objects.py", "tests/acceptance/protected_elf.py"),
    "host": family("host-update host-current host32 host-kit34 host-ports34", "host.py", "tests/acceptance/host_evidence.py"),
    "ports": family("ports ports34", "", "scripts/port_static scripts/check-port-sources.py"),
    "examples": family("templates applications templates33", "templates.py", "examples tests/host/all_examples.py"),
    "editor": family("studio-storage", "studio_storage.py", "tests/host/studio_storage.cjs"),
    "desktop": family("desktop vscode-api desktop33 frontend34", "desktop.py", "tools/studio tools/vscode scripts/check-release.py"),
    "install": family("installed development installed34", "installed.py development.py portable_trial.py", "scripts/prepare-examples.py"),
    "relocate": family("relocation", "relocation.py", "tests/host/build_routes.py"),
    "ram": family("storage-ram storage-boards storage-files development",
                  "storage.py storage.c dual.py store_card.rs store_board.py capture.py files.py development.py",
                  "scripts/storage_files.py community/storage examples/dual_storage docs/STORAGE.md"),
    "records": family("mixstore", "mixstore.py mixstore dual.py", "tests/simulation/include examples/dual_storage"),
    "media": family("media-builds storage-boards pair-guard media32",
                    "media.py media_adapter.c media_check.py media32.py store_board.py pair.py pair_guard.c",
                    "scripts/dual_media.py examples/sd_read examples/storage_demo docs/STORAGE.md"),
    "sector": family("sector7", "sector7.py sector7 media_adapter.c storage.c capture.py",
                     "tests/hardware/nor_fixture.py tests/hardware/demos.py examples/storage_demo"),
    "nor": family("nor-revoke after-nor", "nor_card.c nor_revoke.py capture.py"),
    "links": family("links link-host", "links links.py link_run.py link_check.py LINKS.md"),
    "four": family("four-fixtures", "FOUR_BOARDS.md bench_sites.py card_reference.py four_results.py "
                   "lab_cards.py lab_links.py lab_restore.py links"),
    "field": family("field30 field-history endpoints", "endpoint_scope.py endpoints.py field30.py FIELD30.md "
                    "lab_can.py lab_vcp.py lab_twins.py twins vcp can"),
    "repeat": family("rerun-a adc-path", "adc_path.py adc_contrast.py followup.py"),
    "cancel": family("withdraw withdraw-v2 withdraw-incomplete withdraw-read", "withdraw.py withdraw after_night.py"),
    "traffic": family("mailboxes mailboxes-live", "mailboxes.py can after_night.py"),
    "relay": family("relay-builds relay-failed relay-display relay-interrupted relay-builds-v2 relay-live", "relay.py relay relay_display.py"),
    "overnight": family("soak-history soak-pilot can-acquisition soak-night adc-path", "four_soak.py monitor_book.py "
                        "soak_can.py soak_results.py audit_can.py duplex_can.py can NIGHT.md"),
    "card": family("tf-owner", "tf_owner.py links/owner.c links/owner_host.c"),
    "dma": family("dma_model", "", "tests/acceptance/dma_model.py tests/acceptance/dma_model.rs"),
    "timing": family("timing edges trace-lean trace31", "edges.py edge_check.py edge.S.in edge.rs.in timing.py",
                     "docs/acceptance/ALPHA_TIMING.md"),
    "supply": family("supply soak-pilot", "supply.py four_soak.py",
                     "docs/acceptance/ALPHA_SUPPLY.md tests/acceptance/measured.py tests/acceptance/validation/cycles.json"),
    "pll": family("pll pll-reuse", "pll.py pll_reuse.py"),
    "interval": family("mixed-pll mixed-sim mixed-m4 mixed-pilot",
                       "mixed.py night.py mix.py mix account.py diagnostic.py reset_stamp.S.in MONITOR.md"),
    "idle": family("adc-idle", "adc_idle.py diagnostic.py night.py"),
    "adc": family("adc-witness adc-open", "adc.py adc_witness.h capture.py"),
    "limits": family("boundary applicability", "boundary.py boundary applicability.py",
                     "docs/acceptance/ALPHA_BOUNDARY.md tests/acceptance/applicability.json"),
    "origin": family("origins rights origins32", "origins.py", "docs/LICENSE_REVIEW.md scripts/alpha_rights.py"),
    "analysis": family("review screen", "screen.py review_packet.py",
                       "docs/ALPHA_REVIEW.md tests/acceptance/source_inventory.py tests/acceptance/config_complexity.py"),
    "coverage": family("coverage host-coverage host-coverage32", "", "tests/acceptance/coverage_c.py"),
    "performance": family("", "performance.py", "docs/PERFORMANCE.md website/site_data.py"),
    # alpha_release.py pins the review forms, including this study. Its exact bytes
    # are bound downstream by the Git and package identities, avoiding a self-hash.
    "audit": family("", "README.md", "CONTRIBUTING.md tests/acceptance/engineering.py scripts/check-alpha.py "
                    "scripts/check-alpha-release.py scripts/build-alpha.ps1 website/binding.py"),
}

# All 51 checks, including the open timing, diagnostics and research families,
# have an explicit applicability decision. Original scopes and outputs remain in STUDY.
GROUPS = [
    ("cross-root", "relocate", "当前规范化命令与制品按两种路径复建。"),
    ("multiboard ram-files", "boards ram", "已对各自的新制品复验，另见独立双实例实验。"),
    ("oled nor-read nor-scratch nor-littlefs", "boards", "复用历史实板记录，仅限兼容制品。新增 Protected 擦写单列 alpha-sector。"),
    ("measure cache-pair", "boards timing pll", "原 HSI 与本次 PLL 分开计量。"),
    ("time-claim partial-time", "timing interval", "工程估计与实测补充，不扩大承诺。"),
    ("adc-open adc-pair adc-live", "boards adc", "原异常保留，另核对独立常量区与固件内见证。"),
    ("protected-elf", "boards objects", "按更新后的 55 份目标制品检查。"),
    ("shell-apps", "examples desktop", "按装包后实测的示例清单复核。"),
    ("review", "analysis boards media", "按当前源码和镜像重新统计。"),
    ("coverage", "coverage", "原始范围保留，新增插桩另查 Alpha 结果。"),
    ("independent", "analysis coverage origin", "补充工具身份与空白审核材料。"),
    ("functional", "host examples limits", "复查受影响主机命令、示例及计数边界。"),
    ("reference", "boards", "增量比对及重新烧录分开列示。"),
    ("device local-cleanup device-retirement", "host media", "既有检查与本次授权、清理及拒绝用例联合复核。"),
    ("peripherals faults guard-io adc-halted clocks-m4 clocks-m7 h743-dma device-clocks device-recovery",
     "boards", "按配置区分沿用和新制品读回。"),
    ("mandatory", "host objects ram media limits", "强制原保护要求，新增服务仍受约束。"),
    ("models", "host dma limits", "补充回绕和 DMA 投影检查。"),
    ("platform", "ports boards host", "补充 126、155 路由、ABI 与移植审查。"),
    ("development", "examples desktop install host", "见安装后的模板与编辑流程记录。"),
    ("service-policy", "host ram media", "补充多路记录与独占控制器。"),
    ("installed kit-retest", "desktop install", "仅用以追踪旧包。见最新预检包及独立安装烧录。"),
    ("basic device-style", "host ports", "Rust、格式、Clippy 与移植检查已重跑。"),
    ("toolchain", "origin desktop", "按宿主构建及固件工具分别核对。"),
    ("endurance short", "interval boards", "短测单独核对，不相加。"),
    ("account-replay", "boards timing", "沿用前次六组计费投影，四组变化另附 trace31。"),
    ("trace-links", "audit boards host examples", "按当前命令和相关增量镜像索引核对。"),
    ("defect-history reuse", "audit boards", "历史影响、使用限制和新试验分列。"),
    ("research", "timing", "研究附录，不替代配置证明。"),
    ("external-optional", "media links card", "按实物端点与通用组合事务分别复核，原行存入历史。"),
]

# Where a workload has changed, point the active check at the replacement record.
# These changes neither erase the predecessor nor alter its claims or grade.
RENEW = {
    "cross-root": ("relocation", "G474 Standard、F407 Protected 各 26、31 条命令。新增头文件均拒绝 SS454。"),
    "reference": ("retest31", "142 份配置中 127 份精确复用，15 份按变化范围实板复核，保留新发生的三次拒收。原 101 + 41 批次及拒收按原记录保留。"),
    "protected-elf": ("rebuild31", "以 objects 为基准，仅替换更新的 ELF 并对照新扫描。55 份 Protected、155 个应用、176 个线程、7,515 条所选指令，315 个拒绝检查。"),
    "review": ("review", "1,575 个函数的估算与 266 个复核点。超 15 的 133 项保留，另列配置与符号投影。"),
    "coverage": ("coverage", "17 组 C 插桩观测和旧内核 Rust 方向检查。未覆盖项另列。"),
    "shell-apps": ("applications", "本轮目标与仿真清单匹配，实际 Shell、Rust 控制台及组合命令 51、54、40 个。"),
    "development": ("templates33", "43 个 STM32 目标模板、38 个仿真、5 个 SS512。其余工具检查按变更范围复用。"),
    "installed": ("desktop33", "独立目录安装，核对 WebView2、隔离扩展、CLI 与受限模式。真实烧录另有记录。"),
    "account-replay": ("trace31", "15 组共 7,680 个计费区间，按制品重验本轮变化的四组。原六组投影和反例按原条件保留。"),
    "device-style": ("host32", "格式、Clippy、284 个 Rust 测试通过，旧格式错误保持原状态。"),
}


# Where two checks are necessary they remain separate. Recomputed facts are
# labelled by their actual scope. In particular no build-only test grants B13h.
SUPPLEMENTS = [
    ("alpha-build", "D12 A52 B35", "rebuild31", "boards objects",
     "三板工程、固件输入、工具链和规范化命令与目标制品的 142 项对应关系。"),
    ("alpha-host", "A37 B35 B37 D07", "host32", "host examples",
     "14 条受影响命令，含构建影响、权限和服务。未重跑的命令限原条件。"),
    ("alpha-port", "D02 D07", "ports34", "ports",
     "架构与移植静态检查，不能当作新增实板结果。"),
    ("alpha-desktop", "A38 A39 A57", "desktop33", "desktop examples",
     "预检包下的中文目录、15 个原生操作和 23 条 VS Code 命令，含编辑、配置和烧录预演。"),
    ("alpha-deadline", "A38", "frontend34", "desktop editor",
     "存储时限与同相位轮询提示，中英文表单和保存。33 项前端检查与 15 项原生操作。"),
    ("alpha-cli", "A37 A38 A57 D01 D12", "installed", "desktop install boards",
     "前次安装包 CLI 三板 HSI 创建、构建、独立验证和烧录记录，G474 保留原制品范围。"),
    ("alpha-cli-current", "A37 A38 A57 D01 D12", "installed34", "desktop install boards",
     "本轮预检包独立目录，A 与 H7 的 HSI 新建、编辑、配置、编译、独立验证和读回。"),
    ("alpha-reference", "A52 D01 D12", "development", "install examples boards",
     "修复示例对旧 SDK 的误比较，5 份新建工程均匹配。"),
    ("alpha-ram", "A53 A54 B47 B48 B32", "development", "ram host examples",
     "两套独立服务的主机和五个 QEMU 工况，含异常、超额、离线与 Rust 所有者。"),
    ("alpha-records", "A53 A54 B28 B32 B47 B48", "mixstore", "records",
     "QEMU 三路共用记录与另一实例 6 次重建。48 帧检查优先级、拒绝、丢旧、部分写入和确认。"),
    ("alpha-stores", "A53 A54 B47 B48 B28 B32", "storage-boards", "ram media",
     "F407 未定义指令、G474 预算停止、H743 板载 NOR 只读。控制和独立日志均前进。"),
    ("alpha-files", "A53 B48", "storage-files", "ram",
     "FatFs 与 littlefs 各在 RAM 上独立挂载、写入、重挂与读取，QEMU 和分区检查。"),
    ("alpha-device", "B13h", "media32", "ram media",
     "实验性 SDIO、SDMMC1 和 QUADSPI，5 个目标工程和每份 6 个制品反例。实物结果另列。"),
    ("alpha-guard", "B13h", "pair-guard", "media ram",
     "写例程两份目标重建，各 6 个制品反例。主机核对超时不重发、旧槽、部分记录和独立容量。实卡另列。"),
    ("alpha-sector", "B13h", "sector7", "sector media nor ram",
     "H743 仅第 7 扇区。保留 180 tick 写入无成功应答、6 tick 擦除校验未完成两次失败。独立配置写入与完整清理通过，异常后隔离有效。写入中断与移除仍未闭合。"),
    ("alpha-revoke", "B13h", "nor-revoke", "nor media",
     "H743 第 7 扇区只读。32 字节 FIFO 待交付时应用异常，旧请求失效，第 2 代新读通过。不外推写入或卡。"),
    ("alpha-pairs", "A28", "four-fixtures", "four field links",
     "两块 F407 的外部 UART 两方向各 8,192 B，独立外部 CAN 接口 128 轮。原始样本与两端制品分别核对。"),
    ("alpha-frame", "A28", "field30", "four field links",
     "A、B 实物 CAN 4,096 轮，含重启、过滤、背压以及对端暂停后恢复。不涵盖物理断线和总线关闭。"),
    ("alpha-chain", "A28", "relay-live", "four field links relay",
     "三块 F407 各收发 48 轮。Protected A 同时只读卡，Protected B 操作 OLED，Standard C 作为专用串口对端。保留首次 OLED 超时和另一次安装中断。"),
    ("alpha-mailbox", "A28", "mailboxes-live", "four field traffic links",
     "双端各提交 8,192 帧。B 的 6 次仲裁失败未交付，双方 TXOK 与对端接收位图一致。"),
    ("alpha-sdmmc", "A30", "field30", "four field links card",
     "H743 Standard SDMMC1 实体卡识别和单线只读。八次 512 B 与独立裸机摘要相符，范围外拒绝。"),
    ("alpha-sdio", "A30", "rerun-a", "four field links card repeat",
     "F4-A Standard SDIO 只读。8 次共 4,096 B，315 tick，逐次与裸机参照核对。B 插槽的原失败和换卡记录保留，不能据此外推。"),
    ("alpha-external-match", "A28 A30", "endpoints", "four field links card repeat relay traffic",
     "按原始编号复审。逐项校验制品、模式与实际对端，原合并 UNKNOWN 转入历史。"),
    ("alpha-real-owners", "B13h", "field30", "four field links card media nor",
     "F407 TF、H743 TF 和只读 NOR，受限写后恢复及双实例故障隔离。保留首轮超限和 FIFO 错误。"),
    ("alpha-cancel", "B13h", "withdraw-read", "four field media cancel",
     "以真实 CMD17 的命令、数据通路和剩余长度为证，分开核对取消、超时、异常与重新授权。不外推在途写。"),
    ("alpha-night-observe", "C09", "soak-night", "overnight interval adc idle",
     "分板对照有效首末快照及每组留存的首个拒绝包。仅计相同字值，不推断全部失败或 ADC 故障。"),
    ("alpha-independent-adc", "C09", "rerun-a", "four field repeat adc idle",
     "板内核对、VCP 第 549 轮固定副本、Flash 与 SRAM 的多速率在线采样、停核对照。保留调试观测分歧。"),
    ("alpha-chips", "A22c", "storage-boards", "ram media adc nor field four relay links",
     "F407 I²C2 屏幕关屏应答与 H743 板载 NOR 读成功。未覆盖外接通用组合读。"),
    ("alpha-adc", "C09", "adc-witness", "adc",
     "板内摘要与静态对照。48 组不停核读取均有对照区错误。停核完整提交复核通过，不能确定根因。"),
    ("alpha-idle", "C09", "adc-idle", "idle adc install",
     "F407 隔离镜像只改一个空闲指令。在线参考字错读 0 与 1278，两份固件自检均通过。C09 仍开放。"),
    ("alpha-pll", "C08 C10 C11", "pll", "pll performance",
     "Standard，144、120、160 MHz 和 M7 指令缓存对照。14 项均值、P99、P99.9 与峰值。"),
    ("alpha-cost", "C03", "edges", "timing pll interval",
     "补充八项工程观测。计量点未覆盖完整进出、全部屏蔽路径及用户有效 CPU 供应。"),
    ("alpha-supply", "C12", "timing", "timing interval",
     "枚举 40 个相位，第二项无余量。增加阻塞、干扰和抖动使条件分析失败。4 ms 承诺仍缺前提。"),
    ("alpha-phases", "C12", "supply", "timing supply interval field four cancel",
     "10 组配置、6,400 个相位对照。混合负载按现有条件最小余量 1 tick，额外 1 tick 干扰可导致供应不足。"),
    ("alpha-budget", "D03 B35", "trace31", "timing boards",
     "按当前配置重验变化的计费轨迹，只覆盖有限个数值关系。"),
    ("alpha-stress", "B28 B29 B32 C13", "mixed-pll", "interval",
     "三板 120 秒混合负载，独立采集启动次数、故障、超额、日志、代数、栈与计数进展。"),
    ("alpha-long", "C06", "soak-night", "interval nor overnight four",
     "12 小时 H7 与 F4-B 通过。A 进度不足，C 进度不足且缺 10 组。CAN 单独评估。旧 H743 计数回退根因尚未确定。"),
    ("alpha-night-history", "C06", "soak-history", "interval overnight four",
     "保留短试验、重启前后的拒收、C 板修复记录与先导。不同实验的时间不能合并。"),
    ("alpha-limits", "B19 B29 B32", "boundary", "limits",
     "O0、O2 主机加速回绕、调度、旧资源拒绝、反复故障与背压。未引入正式固件后门。"),
    ("alpha-applicability", "D09 D13", "applicability", "limits",
     "9 个条件性 N/A 的依据、拒绝检查和重新纳入规则。"),
    ("alpha-review", "D05 D06 D11", "screen", "analysis coverage",
     "按 147 项配置检查目标符号和测试边界。未匹配符号不得推定完全未用。"),
    ("alpha-tools", "D12", "origins32", "origin",
     "15 项工具未变，ss 与 ss-verify 分别复核。5 个上游摘要，1 个仅本地归档。身份与来源分列。"),
    ("alpha-audit", "D08", "review", "analysis coverage origin",
     "已准备空白审核表，C 和 Rust 的已覆盖范围不同，独立审核、完整覆盖率和资格证据未取得。"),
    ("alpha-license", "D13", "rights", "origin",
     "核对复用边界、第三方字节和待确认事项。公开分发仍为 HOLD。"),
]
OPEN = set("A22c B13h C03 C06 C09 C12 D08".split())
FIRMWARE = "core kernel arch app comm driver dynamic multicore service sdk/c sdk/rust platform proof " \
           "tools/config tools/cli tools/verify tools/profiles Cargo.lock Cargo.toml"


def dependencies(tags):
    names = ["sdk", *tags.split()]
    return list(dict.fromkeys([*POLICY, *(v for name in names for v in DEPS[name])]))


def domains(original):
    return sorted({v for item in original["checks"] for v in [*item["inputs"], item["record"]]})


def snapshot(original, cache):
    roots = domains(original)
    scope.tree_id(c.ROOT, roots, cache)
    return {p: h for key in roots for p, h in cache[key].items()}


def select(files, roots):
    return {k: v for k, v in files.items()
            if k in roots or (not k.endswith(".md") and any(k.startswith(r + "/") for r in roots))}


def verify_prior(study, cache):
    original = study["prior"]
    require(study["base"] == BASE and c.identity(original) == ORIGINAL and len(original["checks"]) == 51
            and len(original["superseded"]) == 6, "incorrect starting policy")
    now = snapshot(original, cache)
    require(c.identity(now) == study["new"], "changed reviewed inputs")
    before = now.copy()
    for path, (first, last) in study["changed"].items():
        require(first != last and now.get(path) == last, "unreviewed delta " + path)
        if first is None:
            del before[path]
        else:
            before[path] = first
    require(len(before) == 1149 and c.identity(before) == study["old"], "incomplete prior file map")
    for row in original["checks"]:
        require(before[row["record"]] == row["sha256"]
                and c.identity(select(before, row["inputs"])) == row["input_id"], "prior input mismatch " + row["id"])
    require(c.identity(study) == PIN and study["groups"] ==
            {k: scope.tree_id(c.ROOT, dep, cache) for k, dep in DEPS.items()}, "unreviewed transition")
    return original


def endpoint_replacements(prior):
    """Both ends must be hardware observations. Never infer Protected storage from A30."""
    import endpoint_scope
    import after_night
    import followup
    import relay

    previous = endpoint_scope.review()
    active, = (r for r in prior["checks"] if r["id"] == "external-optional")
    require(all(previous[0]["original"][k] == active[k] for k in ("id", "status", "claims", "record")),
            "different predecessor")
    followup.check(c.read(followup.SAVED))
    relay.validate(c.read(relay.RESULT), relay.load())
    for kind, (_, name) in after_night.KINDS.items():
        after_night.validate(kind, c.read(c.RECORDS / (name + ".json")), after_night.plan(kind))
    return previous


def build(study):
    cache = {}
    prior = verify_prior(study, cache)
    routes = {}
    for ids, keys, why in GROUPS:
        for key in ids.split():
            require(key not in routes and why, "ambiguous dependency")
            routes[key] = (keys, why)
    require(routes.keys() == {r["id"] for r in prior["checks"]}, "unmapped prior check")
    policy = deepcopy(prior)
    policy["superseded"].extend(endpoint_replacements(prior))
    policy["checks"] = [r for r in policy["checks"] if r["id"] != "external-optional"]
    for item in policy["checks"]:
        code = item["id"]
        deps, note = routes[code]
        item["inputs"] = list(dict.fromkeys([*item["inputs"], item["record"], *dependencies(deps)]))
        if code in RENEW:
            result_key, meaning = RENEW[code]
            item["record"] = result(result_key)
            item["scope"] = meaning
        else:
            item["scope"] = note + " 原记录范围为" + item["scope"]
    for code, keys, file, tags, label in SUPPLEMENTS:
        claims = keys.split()
        grades = {"UNKNOWN" if k in OPEN else "PASS" for k in claims}
        require(len(grades) == 1 and result(file) in dependencies(tags), "mixed or unbound row")
        policy["checks"].append(dict(id=code, claims=claims, scope=label, status=grades.pop(),
                                     record=result(file), inputs=FIRMWARE.split() + dependencies(tags)))
    for row in policy["checks"]:
        row["sha256"] = c.digest(c.ROOT / row["record"])
        row["input_id"] = scope.tree_id(c.ROOT, row["inputs"], cache)
    return policy


def validate(data, expected):
    require(data == expected, "different claim, status, path, evidence or watched input")


def check(data, negative=False):
    expected = build(c.read(STUDY))
    validate(data, expected)
    table = scope.catalogue(scope.historical())
    results = scope.evaluate(table, data)
    require({key for key in table if scope.outcome(key, results) == "UNKNOWN"} == OPEN | scope.EXTENSIONS
            and all(scope.outcome(k, results) != "FAIL" for k in table)
            and scope.NA == scope.REVIEWED_SCOPE, "changed acceptance, review the transition")
    for mode, number in (("Standard", 23), ("Protected", 52)):
        report = scope.assess(mode, [], table, results)
        require(len(report["criteria"]) == number and report["result"] == "PASS", "core reference changed")
    for option in ("A29", "A30", "B13h"):
        report = scope.assess("Protected", [option], table, results)
        require("B13h" in report["unresolved"] and report["result"] == "UNKNOWN", "storage overclaim")
    for mode, ids in (("Standard", ["A28", "A30"]), ("Protected", ["A28"])):
        report = scope.assess(mode, ids, table, results)
        require(report["result"] == "PASS" and set(ids) <= report["criteria"].keys(),
                "unsupported external claim")
    print("PASS 51 original checks, 1149 prior files,", len(SUPPLEMENTS), "supplements,",
          len(OPEN), "open engineering items")
    if negative:
        controls(data, expected, table)


def controls(data, expected, table):
    count = 0
    # Timing values can stay identical across distinct images. The supply
    # analysis must also track which builds and pilot runs it describes.
    phases, = (row for row in data["checks"] if row["id"] == "alpha-phases")
    cache = {}
    for source in (result("withdraw-v2"), result("soak-pilot"), "tests/acceptance/validation/cycles.json"):
        remaining = [path for path in phases["inputs"] if path != source]
        require(source in phases["inputs"] and scope.tree_id(c.ROOT, remaining, cache) != phases["input_id"],
                "untracked supply input " + source)
        count += 1
    for i, test in enumerate(data["checks"]):
        trial = deepcopy(data)
        trial["checks"][i]["input_id"] = "0"*64
        try:
            validate(trial, expected)
        except ValueError:
            count += 1
        else:
            raise ValueError("unbound input " + test["id"])
    for change in (lambda x: x["checks"].pop(), lambda x: x["superseded"].pop(),
                   lambda x: x["checks"][-2].update(status="PASS"),
                   lambda x: x["checks"][-1].update(record=result("pll")),
                   lambda x: x["checks"][1]["inputs"].pop()):
        trial = deepcopy(data)
        change(trial)
        try:
            validate(trial, expected)
        except ValueError:
            count += 1
        else:
            raise ValueError("incomplete historical or Alpha record")
    for target, key in (("alpha-stores", "B48"), ("alpha-revoke", "B13h"), ("alpha-pll", "C08"),
                        ("alpha-cli", "A37"), ("alpha-deadline", "A38"), ("alpha-audit", "D08"),
                        ("alpha-cli-current", "A37"), ("alpha-pairs", "A28"), ("alpha-chain", "A28"),
                        ("alpha-frame", "A28"), ("alpha-mailbox", "A28"), ("alpha-sdio", "A30"),
                        ("alpha-sdmmc", "A30"), ("alpha-external-match", "A28"),
                        ("alpha-external-match", "A30"), ("alpha-cancel", "B13h"),
                        ("alpha-long", "C06"), ("alpha-phases", "C12")):
        trial = deepcopy(data)
        row, = (v for v in trial["checks"] if v["id"] == target)
        row["sha256"] = "0"*64
        outcomes = scope.evaluate(table, trial, selected={key})
        require(dict(outcomes[key])[target] == "UNKNOWN" and scope.outcome(key, outcomes) == "UNKNOWN",
                "bad evidence should reopen " + key)
        count += 1
    for record, key in (("four-fixtures", "A28"), ("endpoints", "A28"), ("relay-live", "A28"),
                        ("field30", "A30"), ("rerun-a", "A30")):
        trial = deepcopy(data)
        for row in trial["checks"]:
            if key in row["claims"] and result(record) in row["inputs"]:
                row["input_id"] = "0"*64
        actual = scope.evaluate(table, trial, selected={key})
        require(scope.outcome(key, actual) == "UNKNOWN", "detached external evidence " + key)
        count += 1
    print("PASS", count, "record, history and scope rejections")


if __name__ == "__main__":
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("--negative", action="store_true")
    args = cmd.parse_args()
    check(c.read(scope.CURRENT), args.negative)
