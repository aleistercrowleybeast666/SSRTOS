"""Render per-board evidence tables and CPU samples. No new board access."""
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import baseline
import replay

BASE = Path(__file__).resolve().parent
STAGES = "../../tests/acceptance/checkpoints/"
PROFILE = "../../tests/acceptance/validation/firmware.json"
BOARDS = {
    "f407ve": ("F407", "STM32F407VET6", "Cortex-M4F", 16,
               "本轮没有驱动 OLED、编码器、功率输出或 CAN 总线。旧版 I²C 关屏与 bxCAN 静默回环仅见[历史实验](../TEST_REPORT.md)。FDCAN 用例在此芯片为 N/A。"),
    "g474rc": ("G474", "STM32G474RCT6", "Cortex-M4F", 16,
               "按 RC 标称 256 KiB 限制。密度寄存器的额外读数不扩容，也不阻断合规的小镜像。使用有线探针，未改动 ESP32-S3。FDCAN 为内部回环。"),
    "h743zi": ("H743", "STM32H743ZIT6", "Cortex-M7", 64,
               "缓存是否启用按各镜像判定。DMA 检查覆盖内核暂存与实际控制器，FDCAN 为内部回环。外部 Flash 不在本批。旧长测[计数回退](../SOAK.md)的原因仍未知，后续短测没有消除这项风险。"),
}
SCENARIOS = {
    "core": "调度、抢占、浮点和 IPC", "boot": "启动与低资源运行",
    "compact": "精简路径的延迟样本", "latency": "工作间隔、通知与唤醒",
    "dma": "USART2 寄存器 DMA 超时后复用", "events": "事件链与交付",
    "frames": "字节流、消息与短读", "blocks": "块池所有权和交接",
    "timer": "定时器与对端进度", "adc": "片内 ADC 转换",
    "fdcan": "FDCAN 内部回环", "observer": "只读线程快照",
    "realtime": "周期任务运行", "jobs": "任务执行轨迹",
    "control_loop": "模拟对象与控制器", "partition": "故意不完成作业的分区轨迹",
    "service_load": "后台带载控制与发布", "services": "服务组合和应用控制",
    "telemetry": "遥测与内存介质", "firmware_check": "候选镜像校验",
    "access": "未授权通信与故障后对端", "memory": "非法内存访问与栈保护",
    "device": "设备越权与异常", "recovery": "连续故障及重启限次",
    "timing": "超时、死循环和监督者", "lifecycle": "暂停保留、四代重建及残留",
    "quota": "预算比较与跨切换计费", "records": "C / Rust 定长记录与订阅",
    "dma_recovery": "DMA 在途故障、取消与再用", "lock_recovery": "持锁故障、移交与超时",
    "stepped": "分步事务、空接收和权限", "adc_window": "ADC 分步与时间窗",
    "lock_trace": "持锁故障与计费轨迹", "io_trace": "分步收发与计费轨迹",
    "adc_trace": "ADC 窗口与计费轨迹",
}
SHORT = {"same_inputs": "同输入", "same_artifact": "同制品复用", "UNKNOWN": "无匹配", "FAIL": "匹配失败"}
MASKS = ("svc", "systick", "pendsv", "compare", "fault", "external")
TRACE = ("quota", "lock_trace", "io_trace", "adc_trace")


def checkpoint(label):
    return f"[{label}]({STAGES}{label}.json)"


def stamp(iso):
    return (datetime.fromisoformat(iso) + timedelta(hours=8)).strftime("%m-%d %H:%M:%S")


def md_table(headers, rows):
    values = [headers, ["---"] * len(headers)]
    for row in rows:
        if len(row) != len(headers):
            raise ValueError((headers, row))
        values.append(row)
    return "\n".join("| " + " | ".join(str(v).replace("|", "&#124;") for v in row) + " |" for row in values)


def count_sample(case, obs):
    if not obs or obs["result"] != "PASS":
        return "—"
    snap = obs.get("snapshots", [{}])[-1]
    if case in TRACE:
        info = obs["trace"]["summary"]
        return f"{info['intervals']} 段，合并 {info['coalesced_ticks']}"
    if case == "observer":
        return f"快照代数 {obs['generation']}"
    if case in ("control_loop", "compact", "jobs", "partition", "latency", "service_load"):
        return f"{obs['format']} × {obs['count']}"
    if case == "lifecycle":
        return f"第 {snap['generation']} 代，{snap['rounds']} 轮"
    if case == "dma_recovery":
        return f"完成 {snap['success']}，超时 {snap['timeouts']}"
    if case == "access":
        return f"拒绝 {snap['acknowledged_denials']}，停止后 {snap['after_stop']} 轮"
    if case == "records":
        return f"队列 {snap['queue']}，停止后 {snap['after_stop']} 轮"
    if case == "dma":
        return f"传输 {obs['copied_bytes']} B，缓存行 {obs['checked_cache_lines']}"
    if case == "adc":
        return f"{snap['conversions']} 次转换"
    if case == "fdcan":
        return f"内部 {snap['frames']} 帧"
    if case == "services":
        return f"发布 {snap['published']}，消费 {snap['consumed']}"
    if case == "telemetry":
        return f"{snap['packets']} 包，文件 {snap['file_bytes']} B"
    if case == "stepped":
        return f"发送完成 {snap['completed_tx']}，空接收 {snap['empty_rx']}"
    if case == "lock_recovery":
        return f"移交 {snap['handoffs']}，超时 {snap['timeouts']}"
    if case == "events":
        return f"交付 {snap['deliveries']} 次"
    if case in ("device", "memory", "timing", "recovery"):
        return f"预期事件 {len(obs['events'])}，{snap['rounds']} 轮"
    return f"{snap['rounds']} 轮" if "rounds" in snap else "见原始记录"


def failure_text(label, key):
    reason = replay.KNOWN_FAILURES[label, key]
    text = {
        "C0": "无接线串口读到无效输入，改用隔离的台架空闲电平",
        "D2a": "首次 DMA 恢复未完成，后续拆分阶段码",
        "D2b": "直接模式完成与 FIFO 标志组合，收紧完成条件",
        "B5": "锁交接断言失败，追加阶段诊断",
        "B5diag": "超时后重试与持有阶段耦合，拆分测试时序",
        "D9a": "服务后台状态与控制样本相位重叠",
        "D9b": "完成计数调整后仍触发原判据",
    }[label]
    return (f"0x{reason:08x} " if isinstance(reason, int) else "") + text


class Evidence:
    def __init__(self, data, records):
        self.data = data
        self.records = records
        self.matches = baseline.check(data, records)
        self.stages = {tag: replay.read(replay.CHECKPOINTS / (tag + ".json")) for tag, _ in records}
        self.stats = Counter(status for status, _ in self.matches.values())
        if set(key.split("-", 1)[1] for key in self.matches) != SCENARIOS.keys():
            raise ValueError("review board-case descriptions")

    def sample(self, board, case):
        key = f"{board}-{case}"
        status, label = self.matches.get(key, ("UNKNOWN", None))
        if status not in ("same_inputs", "same_artifact"):
            return {}
        return self.records[label, key]["observation"]

    def status(self, board, case):
        key = f"{board}-{case}"
        if key not in self.matches:
            return "N/A"
        value, _ = self.matches[key]
        return "PASS" if value in ("same_inputs", "same_artifact") else value

    def revision(self, label, rec):
        raw = rec.get("revision", self.stages[label].get("revision"))
        return replay.STAGES.get(raw, raw)[:13]

    def selected(self, board, mode=None):
        for case in SCENARIOS:
            key = board + "-" + case
            if key not in self.matches:
                continue
            build = self.data["runs"][key]
            if mode and build["mode"] != mode:
                continue
            kind, label = self.matches[key]
            obs = self.sample(board, case)
            yield case, build, kind, label, obs

    def board(self, board):
        short, model, cpu, mhz, notes = BOARDS[board]
        history = [(tag, key, rec) for (tag, key), rec in self.records.items() if key.startswith(board + "-")]
        history.sort(key=lambda item: item[2]["program"]["observed_utc"])
        ids = {r["program"]["idcode"] for _, _, r in history}
        parts = {r["program"]["cpuid"] for _, _, r in history}
        densities = {r["program"]["flash_kib_observed"] for _, _, r in history}
        types = Counter(row[2] for row in self.selected(board))
        totals = Counter(r["observation"]["result"] for _, _, r in history)
        lines = [
            f"# {model} 实板报告",
            "[返回验收](README.md) · [功能](FUNCTIONS.md) · [保护](PROTECTION.md) · [时序](TIMING.md) · [Protected 数据流](PIPELINE.md) · [最小工程与写回](MINIMAL.md)",
            f"**{cpu} · HSI 标称 {mhz} MHz · CMSIS-DAP / SWD**　当前 {sum(types.values())} 种工况，同输入 {types['same_inputs']}，同制品复用 {types['same_artifact']}，FAIL {types['FAIL']}，UNKNOWN {types['UNKNOWN']}。",
            f"板型由实物信息与 SWD 读回共同确认。CPUID `{', '.join(sorted(parts))}`，IDCODE `{', '.join(sorted(ids))}`，密度读回 {', '.join(map(str, sorted(densities)))} KiB。每次烧写先检查身份、保护状态和镜像，再核对实际 Flash。公开材料不含探针号。没有修改保护选项。",
            notes,
            "## 当前制品",
            f"[构建输入与完整摘要]({PROFILE}) · 基线 `{self.data['revision'][:12]}` · 键为 `{board}-工况`。Flash 为编程内容，RAM 为加载或预留字节，含启用的跟踪缓冲。仪表镜像的数值不能代表最小内核。",
            "同输入要求源码输入、内核、工具链和命令摘要全部相同。同制品复用只引用相同板型、配置、工具链、ELF、尺寸、缓存及计费声明的旧观测。采样栏给出最后一份完整快照的累计量或冻结缓冲区长度。暂停表示采样时经调试器暂停，间隔内恢复运行。"
        ]
        for mode in ("Standard", "Protected"):
            rows = []
            for case, build, kind, tag, obs in self.selected(board, mode):
                halted = obs.get("halted_for_snapshots", obs.get("halted_for_sampling"))
                how = "暂停" if halted is True else "在线" if halted is False else "见记录"
                rows.append([f"`{case}` · {SCENARIOS[case]}", self.status(board, case),
                             (checkpoint(tag) if tag else "—") + " " + SHORT[kind], build["image"]["flash"],
                             build["image"]["ram"], count_sample(case, obs), how, f"`{build['elf'][:12]}`"])
            lines.extend([f"### {mode}", md_table(["工况", "结论", "证据", "Flash B", "RAM B", "采样", "读取", "ELF 前缀"], rows)])
        rows = []
        for label, key, rec in history:
            if rec["observation"]["result"] == "FAIL":
                rows.append([checkpoint(label), key.split("-", 1)[1], "FAIL",
                             f"`{rec['program']['elf'][:12]}`", failure_text(label, key)])
        lines += ["## 失败和无效采集",
                  md_table(["批次", "工况", "当时结论", "ELF 前缀", "原因或处置"], rows) if rows else "台账内无已判失败。"]
        lines.append("早期 " + checkpoint("D11tr") + " 的持锁观察器误把单次注入解释成逐帧注入。按原计划检查一次 UDF、完整停用帧及后续重启。重放不新增上板次数。")
        if short == "F407":
            lines.append(checkpoint("D15") + " 的 lifecycle 有三次 UNKNOWN，分别为提交未完成、读回表头不一致、提交未完成。准确原因未定。同 ELF 再读得到两组各两份一致数据，轮次 2229 → 2275，代数 4。")
        if short == "H743":
            lines.append("重启或供电中断前的未完成采集没有接续记时。ADC 读跨轮数据见 " + checkpoint("D11tr") + "。事件链的同制品暂停复读与初始不完整采集见 " + checkpoint("D19b") + "。")
        for tag, record in sorted(self.stages.items()):
            if tag in ("D15", "D11tr", "D19b"):
                continue
            for issue in record.get("acquisition_issues", []):
                if issue.get("case", "").startswith(board + "-"):
                    attempt = f"第 {issue['attempt']} 次" if "attempt" in issue else ""
                    lines.append(f"{checkpoint(tag)} · `{issue['case']}` {attempt}采集 {issue.get('result', 'UNKNOWN')}。{issue['reason']}")
            for key, item in sorted(record.get("retry_readbacks", {}).items()):
                if not key.startswith(board + "-"):
                    continue
                a, b = record["runs"][key]["observation"]["snapshots"]
                lines.append(f"{checkpoint(tag)} · `{key}` 保留同一 ELF 的暂停复读，两组各两份一致数据，轮次 {a['rounds']} → {b['rounds']}。")
        if short == "F407" and "D17" in self.stages:
            lines.append("D17 两次在线读取因错误字段非零被采集器拒绝。adc_trace 的 32 包中有表头重复读成 0x200 的现象。adc_window 的拒绝仅留有错误值。原因未知，不能据此确定目标故障，也不能把这两次读取计为通过。后续完整读回按独立判据评估。")
        lines.extend(["## 所有版本的原始结果",
                      f"按烧录时间排列，北京时间。{totals['PASS']} 个 PASS，{totals['FAIL']} 个 FAIL。记录单位为一次有判据的工况，单次内部可能多次读取。无效读取、未完成的上电区间和重放均不累计为独立验证通过。",
                      md_table(["烧录时间", "批次", "源码", "工况", "模式", "结果", "ELF 前缀"],
                               [[stamp(r["program"]["observed_utc"]), checkpoint(tag), f"`{self.revision(tag, r)}`",
                                 key.split("-", 1)[1], r["program"]["mode"], r["observation"]["result"],
                                 f"`{r['program']['elf'][:12]}`"] for tag, key, r in history]),
                      "电气特性、外设真实负载、整机可靠性及物理执行时间上界未由这些观察证明。"])
        return "\n\n".join(lines) + "\n"

    def observed(self, board, case):
        """Link a current record only, without fallback to a different ELF."""
        tag = self.matches[board + "-" + case][1]
        return checkpoint(tag) if tag else "UNKNOWN"

    def timing(self):
        lines = [
            "# Flash、RAM 和实时性",
            "[验收导航](README.md) · [计费规则](../TIME_PROTECTION.md) · [条件分析](../REALTIME.md) · [驱动路径](../DRIVER_TIMING.md)",
            "本文只使用与当前制品匹配的实板记录。未匹配显示 UNKNOWN，历史优化对照单列。全部时间均为样本，未给出物理 WCET。DWT 可能在休眠或调试时停止。TIM5 在本配置中以标称 HSI 计数，两块 M4 为 16 MHz，H743 为 64 MHz，实际频率未经外部校准。",
            "## 固件占用",
            f"单位为字节，表中每格为 Flash 编程内容 / RAM 加载或预留。包含静态栈、跟踪缓冲与布局预留，不等于实时峰值栈深。板卡的完整工况和 ELF 见 [F407](F407.md)、[G474](G474.md)、[H743](H743.md) 与[构建清单]({PROFILE})。三板都是无外部引脚的台架配置。",
        ]
        cols = [i[0] for i in BOARDS.values()]
        rows = []
        for c in ("boot", "core", "compact", "latency", "events", "services", "control_loop", "service_load",
                  "memory", "lifecycle", "dma_recovery", "records", "quota", "lock_recovery", "lock_trace", "stepped"):
            sizes = [self.data["runs"][b + "-" + c]["image"] for b in BOARDS]
            rows.append([c, self.data["runs"]["f407ve-" + c]["mode"],
                         *(f"{v['flash']} / {v['ram']}" for v in sizes)])
        lines += [md_table(["工况", "模式", *cols], rows),
                  "`compact`、`latency` 和 `quota` 都含测量代码。`lock_trace` 与 `lock_recovery` 适合对比同一负载增加观测的成本。内核最小模板另见[模板构建](TEMPLATES.md)，不能从复合负载中直接扣除应用代码来估算内核。",
                  "## Standard 采样",
                  "SSL2 每轮各记录普通节拍打断工作的间隔、通知到被唤醒线程恢复的间隔以及到期唤醒间隔。表内依次为中位数、P99 和最大值，单位为 DWT 周期。三个量都包含各自探针间的指令。见[测量口径](../LATENCY.md)。"]
        samples = []
        for b in BOARDS:
            for case in ("compact", "latency"):
                o = self.sample(b, case)
                if not o:
                    samples.append([BOARDS[b][0], case, "UNKNOWN", "—", "—", "—", "—"])
                    continue
                def metric(name):
                    m = o["metrics"][name]
                    return " / ".join(f"{m[k]:g}" for k in ("median", "p99", "max"))
                samples.append([BOARDS[b][0], case, o["count"], metric("gap"), metric("notify"),
                                metric("wake"), self.observed(b, case)])
        lines += [md_table(["板", "工况", "轮", "工作间隔", "通知恢复", "到期唤醒", "证据"], samples),
                  "### 带载与固定窗口",
                  "SSP1 的入口至分派区间从 SysTick 软件采样点开始，结束在分派完成前，不包含中断源到异常入口的完整链路。后台服务校验镜像时，另统计控制应用在处理校验期间及之后的活动周期。分区样例刻意让作业不完成以检验到期与超额处置。分派区间和校验中 / 后两列的单位均为 DWT 周期。"]
        rows = []
        for b in BOARDS:
            for c in ("partition", "service_load"):
                o = self.sample(b, c)
                if not o:
                    rows.append([BOARDS[b][0], c, "UNKNOWN", "—", "—", "—", "—", "—"])
                    continue
                active = "—"
                if c == "service_load":
                    active = " / ".join(str(o["response"][k]["maximum"]) for k in ("while_checking", "after_check"))
                rows.append([BOARDS[b][0], c, o["count"], o["released_jobs"], o["deadline_events"],
                             o["entry_to_dispatch"]["maximum"], active, self.observed(b, c)])
        lines += [md_table(["板", "负载", "tick", "发布", "截止事件", "分派区间峰值", "校验中 / 后峰值", "证据"], rows),
                  "## Protected 预算与窗口样本",
                  "SSBT1 只冻结最初 512 个已结算区间。[分账户 Lean 核对](TRACE.md)覆盖本页 12 组真实轨迹。线程和应用共用一次区间的执行量，不能把两者相加。下表以 TIM5 计数给出切换结算间隙和当次超额的峰值。计费超额至结算为止，未包括下一个应用开始运行之前的全部处理。"]
        rows = []
        for b, (short, _, _, mhz, _) in BOARDS.items():
            o = self.sample(b, "quota")
            if not o:
                rows.append([short, "UNKNOWN"] + ["—"] * 8)
                continue
            s = o["trace"]["summary"]
            over = s["observed_peak_excess"]
            rows.append([short, s["intervals"], s["changes_inside_tick"], s["compare_expirations"],
                         s["thread_stop_events"], s["app_stop_events"],
                         f"{s['switch_gap_min']}–{s['switch_gap_max']}", over, f"{over/mhz:.5f}",
                         self.observed(b, "quota")])
        lines += [md_table(["板", "段", "同 tick 变更", "比较到期", "线程停止", "应用停止", "切换间隙",
                            "超额峰值", "标称 µs", "证据"], rows),
                  "### 中断屏蔽区间",
                  "每格为该观察点的最大 TIM5 计数。无有效调用显示 —。只有入口到出口的插桩区间，漏掉的边缘指令、不可屏蔽异常与硬件等待不能视为零。`延后` 是周期时基记录到的最大延后，`合并` 是补推进的节拍数量。"]
        rows, events = [], []
        for b in BOARDS:
            for case in TRACE:
                short = BOARDS[b][0]
                o = self.sample(b, case)
                if not o:
                    rows.append([short, case, "UNKNOWN"] + ["—"] * 9)
                    continue
                info = o["trace"]["summary"]
                masks = [info["masked"][k] for k in MASKS]
                rows.append([short, case, info["intervals"], *(m["peak"] if m["calls"] else "—" for m in masks),
                             info["wall_delay_peak"], info["coalesced_ticks"], self.observed(b, case)])
                if case != "quota":
                    err = info["first_dispatch_period_error"]
                    partner, worker = info["fault_to_peer"], info["fault_to_worker"]
                    events.append([short, case, info["complete_frames"], err["count"], err["maximum"],
                                   partner["maximum"] if partner and partner["count"] else "—",
                                   worker["maximum"] if worker and worker["count"] else "—"])
        lines += [md_table(["板", "负载", "段", "SVC", "SysTick", "PendSV", "比较", "故障", "外设", "延后", "合并", "证据"], rows),
                  "### 窗口启用与故障后执行",
                  "按应用比较两个相邻完整帧中首次分派的间隔与理想帧长的绝对差。该偏差受就绪时间影响，不能替代物理窗口边缘误差。持锁用例仅有一次 UDF，以故障区间的结算点到下一个对端和重建工作线程的首次分派计时，包含有意停用的整帧和分区等待。单位均为 TIM5 计数。",
                  md_table(["板", "负载", "完整帧", "相邻对", "间隔误差峰值", "到对端", "到重建线程"], events),
                  "### 重建优化的历史对照",
                  "相同持锁计划，不同固件。表内依次为故障屏蔽段峰值 / PendSV 屏蔽段峰值 / 合并节拍。每个历史值仅适用于该次实测。D14 在 M4 上反而较慢，仍作为对照保留。"]
        rows = []
        for stage, change in (("D11tr", "初始轨迹"), ("D12", "限制继承传播工作量"),
                              ("D13", "消除重复栈清零"), ("D14", "按字对齐"),
                              ("D15", "每轮填充 32 B")):
            row = [checkpoint(stage), change]
            for b in BOARDS:
                s = self.records[stage, b + "-lock_trace"]["observation"]["trace"]["summary"]
                row.append(f"{s['masked']['fault']['peak']} / {s['masked']['pendsv']['peak']} / {s['coalesced_ticks']}")
            rows.append(row)
        lines += [md_table(["批次", "变化", *cols], rows),
                  "## 八项指标与尚缺的证据",
                  "以下状态专指物理时间上界或供应下界。功能或样本通过与严格上界分别验收。时间公式的变量需要在固定处理器、频率、缓存、总线、驱动集合和资源规模下取值。",
                  md_table(["指标", "已有证据", "数值保证", "下一步"],
                           [[a, b, "UNKNOWN", c] for a, b, c in BOUNDS]),
                  "预算 T 按账户、补充周期计算。若计量无漏段、耗尽后不可继续调度且最后一次到期到结算耗时至多 Δ，累计计费 ≤ T + Δ。Δ 仍需合并时钟误差、比较传播、剩余屏蔽时间、抢占干扰、异常进入和读终点前的指令路径。另一应用的首次执行还要加上清理和分派。给定可用窗口 L、入口损耗 e、内核开销 c、中断占用 i 的上界且账户有足够预算，窗口内可用执行至少 max(0, L−e−c−i)。两式均有前提，不能推出任意用户程序会按时完成。",
                  "[计费与补充](../TIME_PROTECTION.md) · [异常入口至读数](IRQ.md) · [中断和驱动边界](../DRIVER_TIMING.md) · [后续验证](CAPABILITIES.md)"]
        return "\n\n".join(lines) + "\n"


BOUNDS = [
    ("上下文切换", "切换间隙、PendSV 屏蔽段和 SSP1", "覆盖浮点 / 整数、最重 MPU 切换、冷缓存和恢复路径，固定入口及出口指令"),
    ("中断响应", "比较中断、工作间隔与唤醒路径", "硬件触发至 ISR 第一条有效指令，含更高优先级干扰和异常入栈"),
    ("最大不可抢占时间", "六类屏蔽段的有限样本", "核对全部关中断边缘指令、最大对象数和总线等待，包括启动与故障分支"),
    ("IPC 延迟", "通知恢复和消息功能检查", "逐项限定阻塞、广播扇出、最大复制、等待队列和优先级继承"),
    ("预算停止延迟", "授权与结算超额、比较到期处置", "证明硬件到期至最后一条用户指令以及结算的差值，覆盖到期竞争"),
    ("时间窗口误差", "逻辑归属、补推进、分派间隔偏差", "以独立时基对齐窗口边沿，约束迟到与连续干扰，排除计数器整圈丢失"),
    ("故障恢复时间", "持锁故障到对端 / 重建线程的样本", "分离故障检测、DMA 静止、资源回收、初始化、等待及重新调度"),
    ("CPU 供应下界", "有条件的窗口公式和实际分派轨迹", "为入口、中断、总线和共享阻塞逐项提供可审核上界，再合成供应曲线"),
]
