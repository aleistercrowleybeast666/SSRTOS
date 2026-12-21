"""Recheck stored hardware cycles, build facts and conditional schedule inputs without a probe."""
import argparse
import json
from pathlib import Path
import struct
import tempfile
import tomllib

import physical
from physical import PUBLIC, ROOT, baseline, digest, prepare, replay, require
from replay import accept
import samples

BOARDS = ("f407ve", "g474rc", "h743zi")
CASES = ("latency", "benchmark", "jobs", "partition", "service_load", "compact")
OLD = "7505178dc755afb10785fd142315b3118810f5bd"
FIRMWARE = PUBLIC / "firmware.json"
RESULTS = PUBLIC / "cycles.json"
R1 = ROOT / "dist/SSRTOS-0.1.0-windows-x64"


def project(board, case):
    with tempfile.TemporaryDirectory(prefix="ss-cycles-") as folder:
        d = prepare.prepare(board, case, Path(folder).resolve())
        files = {p.name: digest(p) for p in d.iterdir() if p.is_file() and p.name != ".bench-generated"}
        hw, system = [tomllib.loads((d / (n + ".toml")).read_text("utf8")) for n in ("hardware", "system")]
    require(hw["board"] == "SWD-HSI" and hw["mcu"] == prepare.BOARDS[board][0]
            and hw["flash_bytes"] == 131072 and not any(hw.get(n) for n in
            ("dcache", "devices", "external", "sdram", "pins", "vendor", "clock"))
            and bool(hw.get("icache")) == (board == "h743zi" and case == "jobs")
            and system["mode"] == "Standard", "changed benchmark fixture")
    return files, hw, system


def dwt(obs, hz):
    """SSC1 is a fixed table. Pack all original counters including zero-valued deltas."""
    require(set(obs["metrics"]) == set(samples.METRICS) and obs["source"] == "DWT-CYCCNT"
            and obs["benchmark_completed"] is True and obs["all_slots_filled"] is True
            and obs["external_irq_latency"] is obs["physical_stop_bound"] is obs["wcet"] is None
            and obs["clock_hz_measured"] is None, "incomplete capture or unsupported claim")
    raw = bytearray(struct.pack("<4s5I", b"SSC1", 1, 1, hz, len(samples.METRICS), samples.CAPACITY))
    for name in samples.METRICS:
        counters = obs["metrics"][name]["cycles"]
        require(len(counters) == samples.CAPACITY
                and all(type(n) is int and 0 <= n < 2**32 for n in counters), "wrong counter format")
        raw.extend(struct.pack("<33I", samples.CAPACITY, *counters))
    check = samples.decode(bytes(raw), hz)
    require(all(k in obs and obs[k] == value for k, value in check.items()), "altered DWT record")


def replay_one(row, board, case, *, previous=False):
    files, hw, sys = project(board, case)
    p, o = row["program"], row["observation"]
    require(row["source"]["project"] == files and p["flash_kib_observed"] == o["flash_kib_observed"],
            "workload or silicon changed")
    physical.check_identity(row, hw, sys)
    require(o["halted_for_sampling"] is True and o["hsi_field"] is True
            and o.get("frequency_measured", False) is False and o.get("simulated", False) is False,
            "invalid capture conditions")
    if previous:
        require(case == "benchmark" and row["rates"] is None, "unexpected previous clock profile")
    else:
        rates = row["rates"]
        require(rates["source"] == "HSI" and rates["cpu_hz"] == rates["systick_hz"] == hw["cpu_hz"],
                "different clock plan")
    if case == "benchmark":
        dwt(o, hw["cpu_hz"])
    else:
        accept.validate_observation(case, board, o, p["elf"])
    if case in ("latency", "compact"):
        require(o["source_sha256"] == files["latency.c"], "wrong counters")
    if case in ("latency", "compact", "jobs"):
        require(o["flash_programmed"] == row["image"]["flash"]
                and o["ram_reserved"] == row["image"]["ram"], "wrong image sizes")
    if case == "jobs":
        conditional(row["analysis"], files, hw, sys)
        require(row["application"] == o["application_sha256"], "different control binary")


def conditional(report, files, hw, sys):
    """Recompute supply and delay arithmetic independently of the Lean model."""
    require(report["scope"] == "CONDITIONAL_MODEL_ONLY" and report["status"] == "conditional"
            and report["hardware_time_status"] == report["implementation_status"] == "UNKNOWN"
            and report["mcu"] == hw["mcu"] and report["mode"] == "Standard"
            and report["minimum_certificates"] == report["deadline_certificates"] == 2
            and report["gross_shortfall_witnesses"] == 0
            and report["theorems"] == len(report["transitive_axioms"]) == 34
            and all(set(axioms) <= {"propext", "Classical.choice", "Quot.sound"}
                    for axioms in report["transitive_axioms"].values())
            and all(replay.digest(stamp) for stamp in report["inputs"].values())
            and replay.digest(report["log_sha256"])
            and all(report["inputs"][k] == files[k] for k in ("hardware.toml", "system.toml")),
            "wrong conditional proof scope")
    kernel, app = sys["kernel"], sys["apps"][0]
    t, latency = report["timing"], report["latency"]
    require(len(t["rows"]) == len(app["threads"]) == 2
            and t["hardware_bounds_status"] == t["schedulability_status"] == "UNKNOWN",
            "asserted unconditional feasibility")
    window = [False] * kernel["frame_ticks"]
    for w in sys["windows"]:
        for i in range(w["start_ticks"], w["start_ticks"] + w["length_ticks"]):
            require(not window[i] and w["app"] == app["name"], "overlapping or unknown window")
            window[i] = True
    work = app["max_block_ticks"]
    for task, row in zip(sorted(app["threads"], key=lambda item: item["priority"]), t["rows"]):
        ddl = task["deadline_ticks"]
        supply = [sum((window * 2)[i:i+ddl]) for i in range(len(window))]
        touched = (ddl + len(window) - 1) // len(window) + 1
        reserve = touched * (kernel["irq_bound_ticks"] + kernel["overhead_ticks"])
        work += task["wcet_ticks"]
        require(row["entry"] == task["entry"] and row["status"] == "conditional"
                and row["deadline_ticks"] == ddl and row["period_ticks"] == task["period_ticks"] == len(window)
                and row["thread_budget_ticks"] == task["budget_ticks"] >= task["wcet_ticks"]
                and row["app_budget_ticks"] == app["budget_ticks"] >= row["frame_load_ticks"]
                and row["frame_load_ticks"] == sum(t["wcet_ticks"] for t in app["threads"])
                and row["gross_supply_ticks"] == min(supply)
                and 0 <= row["minimum_phase_ticks"] < len(window)
                and supply[row["minimum_phase_ticks"]] == min(supply)
                and row["known_demand_ticks"] == work and row["reserve_ticks"] == reserve
                and row["net_supply_if_stated_bounds_hold"] == min(supply) - row["reserve_ticks"] >= work
                and not row["missing_or_unsupported"], "response or CPU supply mismatch")
    costs = kernel["latency"]
    ticks = hw["cpu_hz"] // kernel["tick_hz"]
    response = sum(n for k, n in costs.items() if k.endswith("_cycles"))
    stop = ticks - 1 + response
    ns = (stop * 1_000_000_000 + costs["min_cpu_hz"] - 1) // costs["min_cpu_hz"]
    require(latency["declared"] == costs and latency["timer"] == "sysTick"
            and latency["hardware_time_status"] == "UNKNOWN" and latency["status"] == "conditional"
            and latency["edge_response_cycles"] == response < ticks and latency["stop_cycles"] == stop
            and latency["stop_ns"] == ns <= costs["stop_limit_ns"]
            and latency["within_stop_limit"] and latency["strictly_before_next_edge"],
            "conditional stop arithmetic mismatch")


def snapshot(board, case, previous=False):
    key = board + "-" + case
    project_dir = ROOT / "target" / ("previous-cycles" if previous else "next-cycles") / key
    receipts = ROOT / "target/live" / (key + ("-previous" if previous else ""))
    row = physical.collect(project_dir, receipts, sdk=R1 if previous else ROOT)
    if case == "jobs":
        base = project_dir / ".ss"
        row["application"] = replay.read(base / "build/image.json")["applications"][0]["bin_sha256"]
        report = replay.read(base / "realtime/report.json")
        require(report["inputs"]["Realtime.lean"] == digest(base / "realtime/Realtime.lean")
                and report["log_sha256"] == digest(base / "realtime/lean.log"), "model or log changed")
        row["analysis"] = report
    return row


def history():
    records = baseline.reference()
    firmware = replay.read(FIRMWARE)
    selected = {}
    for key, (status, label) in baseline.classify(firmware, records).items():
        if status in ("same_inputs", "same_artifact") and key.split("-")[1] in CASES:
            selected[key] = (label, records[label, key])
    return firmware, selected


def compare(old, new, board, case):
    old_obs, new_obs = old["observation"], new["observation"]
    require(all(old["program"][field] == new["program"][field] for field in
                ("board", "model", "cpuid", "idcode", "flash_kib_observed", "mode", "config"))
            and old["source"]["toolchain"] == new["source"]["toolchain"],
            "different workload, build tools or board")
    if case == "benchmark":
        # Compare the actual samples, never infer equality from identical image size.
        return {name: (old_obs["metrics"][name]["max"], new_obs["metrics"][name]["max"])
                for name in samples.METRICS}
    accept.validate_observation(case, board, old_obs, old["program"]["elf"])
    return {}


def check(data):
    prior, selected = history()
    require(data["schema"] == 1 and data["previous_sdk"] == OLD and data["firmware"] == digest(FIRMWARE),
            "archive mismatch")
    expected = {b + "-" + c for b in BOARDS for c in CASES}
    reused, current, older = data["reused"], data["current"], data["previous_dwt"]
    require(set(reused).isdisjoint(current) and set(current) | set(reused) == expected
            and set(older) == set(BOARDS), "incomplete measurement set")
    reference, changes = {}, {}
    for key in sorted(expected):
        b, c = key.split("-")
        if c == "benchmark":
            replay_one(older[b], b, c, previous=True)
            label, old = OLD[:7], older[b]
        else:
            label, old = selected[key]
            require(prior["runs"][key]["project"] == project(b, c)[0], "reference fixture changed")
        if key in reused:
            build = reused[key]
            require(c == "compact" and build["label"] == label and baseline.applies(build, old)
                    and build["project"] == project(b, c)[0] and replay.digest(build["bin"])
                    and replay.digest(build["hex"]), "unjustified compact reuse")
            accept.validate_observation(c, b, old["observation"], build["elf"])
        else:
            row = current[key]
            replay_one(row, b, c)
            pairs = compare(old, row, b, c)
            changes.update({(b, k): v for k, v in pairs.items() if v[0] != v[1]})
        reference[key] = label, old
    print(f"PASS {len(current)} new measurements, {len(older)} previous SDK reruns, "
          f"{len(reused)} identical compact rebuilds. DWT peak changes {changes}")
    return reference


def capture():
    _, selected = history()
    require(replay.read(R1 / "MANIFEST.json")["git"] == OLD, "wrong comparison SDK")
    current, reused = {}, {}
    for b in BOARDS:
        for c in CASES:
            key = b + "-" + c
            if c == "compact" and not (ROOT / "target/live" / key / "flash.json").exists():
                label, old = selected[key]
                d = ROOT / "target/next-cycles" / key
                built, _ = baseline.inspect(d)
                require(baseline.applies(built, old), "new compact measurement needed for " + key)
                reused[key] = dict(built, label=label, bin=digest(d / ".ss/build/firmware.bin"),
                                   hex=digest(d / ".ss/build/firmware.hex"))
            else:
                current[key] = snapshot(b, c)
    return dict(schema=1, previous_sdk=OLD, firmware=digest(FIRMWARE), current=current, reused=reused,
                previous_dwt={b: snapshot(b, "benchmark", True) for b in BOARDS})


TITLE = {"f407ve": "F407VE", "g474rc": "G474RC", "h743zi": "H743ZI"}
OUTPUT = ROOT / "docs/acceptance/MEASUREMENTS.md"


def table(out, heads, rows):
    out.extend(["", "| " + " | ".join(heads) + " |", "|" + " --- |" * len(heads)])
    for cells in rows:
        require(len(cells) == len(heads), "table width")
        out.append("| " + " | ".join(map(str, cells)) + " |")
    out.append("")


def compare_binaries(data):
    """Optional local check. Never normalize an image or treat its digest as unchanged."""
    rel = "arch/arm/runtime.rs"
    lines = [(root / rel).read_text("utf8").splitlines() for root in (R1, ROOT)]
    for board in BOARDS:
        key = board + "-benchmark"
        a, b = (ROOT / "target" / (v + "-cycles") / key / ".ss/build/firmware.bin"
                for v in ("previous", "next"))
        require(digest(a) == data["previous_dwt"][board]["bin"]
                and digest(b) == data["current"][key]["bin"], "wrong local BIN pair")
        left, right = a.read_bytes(), b.read_bytes()
        require(len(left) == len(right), "different span")
        changes = [i for i, pair in enumerate(zip(left, right)) if pair[0] != pair[1]]
        require(len(changes) == 12, "new binary change")
        for offset in changes:
            require(offset >= 8 and offset % 4 == 0, "unaligned location")
            records = [struct.unpack_from("<4I", raw, offset - 8) for raw in (left, right)]
            pointer, size, old, col = records[0]
            ptr, length, new, column = records[1]
            start = pointer - 0x08000000
            require((pointer, size, col) == (ptr, length, column)
                    and 0 <= start < start + size <= len(left)
                    and all(raw[start:start+size].decode().replace(chr(92), "/") == "/sdk/" + rel
                            for raw in (left, right))
                    and old > 0 and new > 0 and lines[0][old-1] == lines[1][new-1],
                    "change outside checked line numbers")
        print("PASS", board, len(changes), "different bytes at matching runtime.rs line records")


def negative_tests(data):
    """Exercise evidence rejection with copies. Never touch the submitted samples."""
    import copy

    for case, path, value in (
        ("benchmark", ["observation", "metrics", "switch", "cycles", 0], 0xffffffff),
        ("benchmark", ["observation", "physical_stop_bound"], 1),
        ("benchmark", ["observation", "model"], "STM32G474RCT6"),
        ("latency", ["observation", "metrics", "notify", "max"], 0),
        ("jobs", ["analysis", "latency", "stop_ns"], 1),
        ("jobs", ["analysis", "timing", "rows", 1, "net_supply_if_stated_bounds_hold"], 11),
        ("jobs", ["analysis", "hardware_time_status"], "PASS"),
        ("jobs", ["analysis", "inputs", "system.toml"], "0" * 64),
        ("jobs", ["observation", "application_sha256"], "0" * 64),
        ("partition", ["observation", "deadline_events"], 0),
        ("service_load", ["observation", "background", "missed"], 1),
    ):
        altered = copy.deepcopy(data["current"]["f407ve-" + case])
        ref = altered
        for key in path[:-1]:
            ref = ref[key]
        require(ref[path[-1]] != value, "bad negative test")
        ref[path[-1]] = value
        try:
            replay_one(altered, "f407ve", case)
        except ValueError:
            continue
        raise AssertionError("accepted inconsistent counter or claim " + str(path))
    print("PASS counter, workload, assumption, identity and claim mutations rejected")


def render(data, reference):
    live = data["current"]
    out = [
        "# 三板时序与资源对照",
        "",
        "[当前矩阵](MATRIX.md) · [原始样本与制品摘要](../../tests/acceptance/validation/cycles.json) · "
        "[重放程序](../../tests/acceptance/measured.py) · [上版构建清单](../../tests/acceptance/validation/firmware.json)",
        "",
        "以下结果限于这三块板、对应 ELF、工具链和负载。固定 HSI，F407VE 与 G474RC 标称 16 MHz，H743ZI 标称 64 MHz。"
        "除注明外关闭缓存。无外部信号、无独立频率校准。DWT 在休眠或调试时可能停计。"
        "时间列均给出原始计数或按配置换算的标称值。所有实测最大值都不能用作 WCET。",
        "",
        "## 同一工程的资源",
        "",
        "每行给出旧版与本轮的 Flash 编程内容及 RAM 装载或预留字节，包含应用和测量缓冲。"
        "基线采用 7505178 保存的适用工况，benchmark 用该版本便携 SDK 同台重建和重测。"
        "复用必须核实配置、工具链、镜像、布局及观测来源。未重刷的行保留原日期。"
        "名称相同、占用相同都不足以转移证据。"
    ]
    rows = []
    for b in BOARDS:
        for c in CASES:
            name = b + "-" + c
            label, old = reference[name]
            current = live.get(name, old)
            origin = "复用" if name in data["reused"] else "实测"
            a, z = old["image"], current["image"]
            baseline_label = label if c == "benchmark" else f"[{label}](../../tests/acceptance/checkpoints/{label}.json)"
            rows.append((TITLE[b], c, baseline_label, f'{a["flash"]} → {z["flash"]}',
                         f'{a["ram"]} → {z["ram"]}', old["program"]["elf"][:12],
                         current["program"]["elf"][:12], origin + " " + current["observation"]["observed_utc"]))
    table(out, ["板", "工况", "基线", "Flash B", "RAM B", "旧 ELF 前缀", "本轮 ELF 前缀", "来源 UTC"], rows)
    out += ["## 系统调用、切换、调度与中断",
            "",
            "Standard、MPU、四应用五线程、1 kHz、体积优化、关闭 LTO。见[工作负载](../../examples/benchmark/README.md)"
            "与[打点位置](../../arch/arm/runtime.rs)。每项每板各 32 个样本。格内为上版最大值 → 本轮最大值（本轮中位数），单位为周期。"
            "前七项只含成功系统调用的 Rust 分派体。switch 计 Rust 保存状态至选择下一上下文，包含可选恢复和 MPU 子区间。"
            "wake 和 restart 计立即交接至调度选择。budget_stop 从耗尽配额的节拍处理体到选出另一上下文。"
            "systick_phase 由 SysTick 寄存器读得，是周期内相位，无法排除整周期延迟。其他项由 DWT 取得，区间有重叠。"]
    rows = []
    for name in samples.METRICS:
        row = [name]
        for b in BOARDS:
            old = data["previous_dwt"][b]["observation"]["metrics"][name]
            new = live[b + "-benchmark"]["observation"]["metrics"][name]
            row.append(f'{old["max"]} → {new["max"]} ({new["median"]:g})')
        rows.append(row)
    table(out, ["观察区间", *TITLE.values()], rows)
    out += ["本地保留的三对 benchmark BIN 各有 12 个字节不同。逐个按小端地址、长度、行和列解析，"
            "这些位置均对应 arch/arm/runtime.rs 的行号，逐行核对上版与本轮源码对应行文本相同。"
            "可在保留两组制品的台架加 --compare-binaries 复查。此解释只覆盖这三个 BIN，原始摘要均保留。"
            "最大值相同也不能证明执行等价。", "", "## 双线程通知与栈",
            "",
            "Standard 平坦地址空间、1 kHz、体积优化、LTO。每组 256 轮。直接读取 SysTick 当前值，工作间隔是低优先级线程两次读数间的最大跨度。"
            "通知从发送前打点至等待线程返回，包含切换。唤醒从节拍边界到睡眠返回。"
            "每格为本轮或已注明复用的中位数 / P99 / 最大值，单位为周期。紧凑栈水位仅表示填充值变化的后缀长度。"]
    rows = []
    for b in BOARDS:
        for c in ("latency", "compact"):
            k = b + "-" + c
            o = live.get(k, reference[k][1])["observation"]
            row = [TITLE[b], c, o["msp"], o.get("watermark", {}).get("changed_suffix", "—")]
            for metric in ("gap", "wake", "notify"):
                v = o["metrics"][metric]
                row.append(f'{v["median"]:g} / {v["p99"]} / {v["max"]}')
            rows.append(row)
    table(out, ["板", "工况", "MSP B", "变化 B", "工作间隔", "到期唤醒", "通知到恢复"], rows)
    out += ["## 周期任务与有条件的调度分析",
            "",
            "Standard jobs，500 Hz，MPU，H743 仅此配置请求 I-cache。两个线程各 32 次完整作业。"
            "表内为最大周期数，经过时间含抢占和完成调用，起点是调度器选中该线程，不能从中推导释放前的等待上界。"
            "详情见[作业记录器](../../arch/arm/job_log.rs)。"]
    rows = []
    for b in BOARDS:
        name = b + "-jobs"
        new = live[name]
        for before, group, task in zip(reference[name][1]["observation"]["grouped"], new["observation"]["grouped"],
                                       new["analysis"]["timing"]["rows"]):
            rows.append((TITLE[b], task["entry"], group["jobs"], before["elapsed_cycles"]["maximum"],
                         group["elapsed_cycles"]["maximum"], group["largest_syscall_body"]["maximum"],
                         group["syscall_bodies"]["maximum"], group["crossed_tick"], group["redispatched"]))
    table(out, ["板", "任务", "作业", "旧经过", "新经过", "单次调用体", "每作业调用体总和", "跨 tick", "重派"], rows)
    out += ["[教学配置](../../examples/realtime/system.toml)假设同步帧释放，无独立抖动和自挂起。周期为 40 tick。"
            "三个窗口在 [0,8)、[18,28)、[35,39)。每帧应用预算 16，两个线程分别为 6 和 8。"
            "假设执行成本至多 3 和 6，阻塞至多 1。每触及一帧，为 IRQ 和调度各预留 1。"
            "按最多两帧计入 4 tick，枚举所有起始相位计算最小毛供应，再扣除预留。"
            "需求按固定优先级叠加本线程和更高优先级任务的执行成本及一次阻塞。以下单位为 tick。"]
    rows = []
    for task in live["f407ve-jobs"]["analysis"]["timing"]["rows"]:
        net, demand = task["net_supply_if_stated_bounds_hold"], task["known_demand_ticks"]
        rows.append((task["entry"], task["deadline_ticks"], task["gross_supply_ticks"],
                     task["reserve_ticks"], net, demand, net-demand))
    table(out, ["三板同配置", "期限", "最小毛供应", "预留", "条件净供应", "需求", "条件余量"], rows)
    out += ["**Adjust_Run 条件余量为零。** 任一假设增加一个 tick 就要重新计算。"
            "下表给出的停止界只在[模型输入](../REALTIME.md)全部成立时适用。"
            "边沿开销包含交付、屏蔽、更高优先级中断、异常、节拍、调度、FPU、MPU、内存和争用十项。"
            "另加一个采样周期减 1，再以假设最低主频向上取整换算。该算式只用于本表的 Standard SysTick 方案。"]
    rows = []
    for b in BOARDS:
        r = live[b+"-jobs"]["analysis"]
        z = r["latency"]
        rows.append((TITLE[b], z["declared"]["min_cpu_hz"], z["edge_response_cycles"], z["sampling_cycles"],
                     z["stop_ns"], z["declared"]["stop_limit_ns"], r["theorems"], r["hardware_time_status"]))
    table(out, ["板", "最低 Hz 假设", "边沿开销", "采样等待", "条件上界 ns", "示例目标 ns", "模型定理数", "硬件保证"], rows)
    out += ["执行过 `ss realtime <工程> --strict --require-latency` 及其 `--check`，并以独立的窗口枚举和整数计算复核。"
            "Lean 核查数值模型。物理干扰、任务成本和阻塞的完整上界仍缺证。"
            "把 4 ms 当作硬件承诺的项目不能凭本例通过。",
            "", "## 时间窗口与后台工作", "",
            "partition 和 service_load 均关闭缓存，分别采集连续 1024 个已提交节拍。"
            "partition 在 500 Hz 下有 128 个八节拍帧，持续运算的线程用于触发预算耗尽和到期检查。"
            "重放逐项核对完整帧内的分派、扣账、释放与到期序列。进入处理至选择线程的区间不含全部异常进出指令。"
            "相邻节拍偏差只取非休眠的可比区间，以配置周期为参照。"]
    rows = []
    for b in BOARDS:
        k = b + "-partition"
        o = live[k]["observation"]
        v = o["active_tick_intervals"]
        deviation = max(abs(v[n] - o["cycles_per_tick"]) for n in ("minimum", "maximum"))
        rows.append((TITLE[b], o["released_jobs"], o["deadline_events"], o["exhaustion_events"],
                     reference[k][1]["observation"]["entry_to_dispatch"]["maximum"],
                     o["entry_to_dispatch"]["maximum"], o["limit_entry_to_dispatch"]["maximum"],
                     v["count"], deviation))
    table(out, ["板", "释放", "到期事件", "耗尽", "旧调度峰值", "新调度峰值", "耗尽时调度峰值", "活动间隔数", "最大偏差"], rows)
    out += ["service_load 为 1 kHz。每 4 tick 释放一次控制任务，期限 1 tick，背景应用校验候选固件。"
            "每行各有 256 次释放，分组记录从 tick 入口至选中线程的最大周期数，未涵盖外部传感器和执行器。"]
    rows = []
    for b in BOARDS:
        k = b + "-service_load"
        o = live[k]["observation"]
        prev, resp = reference[k][1]["observation"]["response"], o["response"]
        row = [TITLE[b], o["background"]["missed"], resp["releases"]]
        for group in ("while_checking", "after_check"):
            row += [resp[group]["count"], f'{prev[group]["maximum"]} → {resp[group]["maximum"]}']
        rows.append(row)
    table(out, ["板", "漏期计数", "释放", "校验中样本", "旧 → 新", "校验后样本", "旧 → 新"], rows)
    out += ["## 复查与限制", "",
            "在源码仓库运行 `python tests/acceptance/measured.py --check`。"
            "旧 SDK 重测与新采样分别存入 `previous_dwt` 和 `current`，原制品复用列在 `reused`。"
            "检查器重建 SSC1 计数表，重放原始 SSL2、SSJ1、SSP1 数据，并拒绝配置、频率、工具身份或任务不一致的对照。"
            "三板并非同一主频或相同存储系统，不据此排序架构。"
            "单次采样无法量化环境变化、不同初始相位和芯片批次带来的波动。",
            "",
            "独立的 Protected 计费见 [M4](../../tests/acceptance/validation/clock-m4.json) 和 "
            "[M7](../../tests/acceptance/validation/clock-m7.json)。TIM5 的单位不一定等于 CPU 周期。"
            "上述 Standard 结果不能替代 Protected 的时间与隔离验证。"]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="archive verified logs, no physical access")
    parser.add_argument("--check", action="store_true", help="also verify generated report")
    parser.add_argument("--write", action="store_true", help="regenerate the report")
    parser.add_argument("--compare-binaries", action="store_true", help="requires both retained SDK builds")
    parser.add_argument("--negative", action="store_true", help="reject inconsistent counters and claims")
    args = parser.parse_args()
    result = capture() if args.collect else replay.read(RESULTS)
    report = render(result, check(result))
    if args.negative:
        negative_tests(result)
    if args.compare_binaries:
        compare_binaries(result)
    if args.check:
        require(report.encode() == OUTPUT.read_bytes(), "measurement report outdated")
    if args.write:
        OUTPUT.write_text(report, encoding="utf8", newline="\n")
    if args.collect:
        with RESULTS.open("x", encoding="utf8", newline="\n") as output:
            json.dump(result, output, sort_keys=True, separators=(",", ":"))
            output.write("\n")
