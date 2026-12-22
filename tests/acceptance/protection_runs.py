"""Offline Protected observations, performance limits and invalid samples."""
import argparse
import copy

import physical
from physical import PUBLIC, ROOT, replay, require

REPORT = ROOT / "docs/acceptance/PROTECTED_RUNS.md"
BOARDS = ("f407ve", "g474rc", "h743zi")
NAMES = ("memory", "records", "dma_recovery", "lock_trace", "io_trace", "adc_trace")
CLOCKS = ("quota-hsi", "quota-pll")
LABEL = dict(zip(BOARDS, ("F407", "G474", "H743")))
INCIDENTS = {"g474rc-records": [158], "g474rc-adc_trace": [431, 875], "h743zi-io_trace": []}


def original():
    data = {}
    for name in ("guard-core", "guard-io", "adc-f407", "clock-m4", "clock-m7"):
        block = replay.read(PUBLIC / (name + ".json"))
        for key, row in block.items():
            if row["program"]["mode"] == "Protected" and not key.endswith("-adc_window"):
                require(key not in data, "duplicate sample")
                data[key] = row
    return data, replay.read(PUBLIC / "guard-incidents.json")


def inputs():
    import revision
    archived, report = original()
    builds = revision.active()
    live = replay.read(revision.RETEST)
    selected = {k: live[k] for k in live.keys() & archived.keys()}
    require(selected.keys() == {b + "-adc_trace" for b in BOARDS} | {"f407ve-io_trace"},
            "incomplete updated workload set")
    for key, sample in selected.items():
        revision.verify_live(key, builds, sample)
    data = {**archived, **selected}
    for k, row in data.items():
        key = k.removesuffix("-hsi")
        revision.bd.same_receipt(key, builds["runs"][key], builds["extra"][key], row)
    return data, report


def check_incidents(rows, report):
    require(report["schema"] == 1 and len(report["incidents"]) == len(INCIDENTS)
            and {n["case"] for n in report["incidents"]} == set(INCIDENTS), "missing rejected reads")
    for notice in report["incidents"]:
        k = notice["case"]
        row = rows[k]
        markers = INCIDENTS[k]
        times = [o["observed_utc"] for o in (row["observation"], *row.get("repeat", []))]
        require(notice["elf"] == row["program"]["elf"] and notice["operation"] == "SS721"
                and notice["operation_status"] == "FAIL" and notice["sample"] == "UNKNOWN"
                and notice["recheck"] == times and notice["rejected_attempts"] == max(1, len(markers)),
                "misclassified observation failure")
        require(notice["read_markers"] == [[[0, n, 0, 0, 0]] * 2 for n in markers]
                and ("no complete publication" if markers else "timed out") in notice["error"],
                "invalid diagnostic changed")


def check(rows, report):
    require(set(rows) == {b + "-" + c for b in BOARDS for c in NAMES + CLOCKS},
            "six guard plans plus two budget clocks required per board")
    # The G474 ADC rejection belongs to the prior ELF. Preserve its binding.
    check_incidents(original()[0], report)
    count = 0
    for key, row in rows.items():
        b, c = key.split("-", 1)
        require(row["program"]["mode"] == "Protected", "Protected firmware required")
        if c in CLOCKS:
            n = physical.clock(b, "quota", c.split("-")[1], row)
        else:
            n = physical.rerun(b, c, row)
        obs = row["observation"]
        require(n == (512 if c in CLOCKS or c.endswith("_trace") else 0),
                "wrong trace length")
        if n:
            s = obs["trace"]["summary"]
            require(s["coalesced_ticks"] == 0 and s["intervals"] == n
                    and s["proven_stop_bound"] is None and s["numerical_wcet"] is None,
                    "unsupported timing claim or merged ticks")
            if c in CLOCKS:
                # The original HSI-only wire format used cycles_per_tick at CPU rate.
                hz = row["rates"]["cpu_hz"] if c == "quota-hsi" else s["counter_hz"]
                unit = s["cycles_per_tick"] if c == "quota-hsi" else s["counts_per_tick"]
                require(hz == row["rates"]["budget_hz"] and unit == row["image"]["timer"]["unit_counts"]
                        and s["observed_peak_excess"] * 2 < unit
                        and s["thread_stop_events"] > 0 and s["app_stop_events"] > 0,
                        "comparison, period or account coverage")
            count += n
    return count


def reject_changes(rows, report):
    def negative(key, change):
        bad = copy.deepcopy(rows[key])
        change(bad)
        try:
            check({**rows, key: bad}, report)
        except ValueError:
            return
        raise ValueError("invalid evidence accepted for " + key)

    negative("g474rc-records", lambda r: r.pop("repeat"))
    negative("f407ve-dma_recovery", lambda r: r["observation"]["snapshots"][1].update(cleaned=0))
    negative("h743zi-quota-pll", lambda r: r["observation"]["trace"]["summary"].update(proven_stop_bound=0))
    negative("f407ve-lock_trace", lambda r: r["observation"]["trace"]["rows"][1].__setitem__(4, 0))
    negative("g474rc-io_trace", lambda r: r["program"].update(lean_theorems=0))
    changed = copy.deepcopy(report)
    changed["incidents"][0]["operation_status"] = "PASS"
    try:
        check_incidents(original()[0], changed)
    except ValueError:
        return
    raise ValueError("discarding a sample rejection was accepted")


def table(out, header, rows):
    out.extend(["", "| " + " | ".join(header.split()) + " |", "|" + " --- |" * len(header.split())])
    out.extend("| " + " | ".join(map(str, row)) + " |" for row in rows)
    out.append("")


def render(data, report):
    count = check(data, report)
    out = [
        "# Protected 三板保护与时间实测",
        "",
        "[当前范围](MATRIX.md) · [Standard 基线、周期任务和条件分析](MEASUREMENTS.md) · "
        "[预算机制](../TIME_PROTECTION.md)",
        "",
        f"三块板各有 8 个不同镜像，{count} 个受测分派区间。"
        "每个镜像都经过配置证明、构建核查、烧录校验和加载段比对。每次观察读取两个暂停快照，"
        "间隔内允许运行。SSBT1 记录开机后前 512 个结算区间，取满即冻结，后续快照不会增加样本数。"
        "各表只描述对应固件，计数器按读回的静态方案解释，频率未经独立仪器校准。",
        "",
        "## 空间、通信和生命周期",
        "",
        "memory 使四个应用分别触发访问内核、访问另一应用、语言边界异常和栈保护异常。"
        "核对异常归属、状态、地址或栈位置。records 核对候选应用异常停止后仍工作的队列和 State。"
        "表中进展量为两次快照差值。DMA 列为末次快照的累计成功、预期超时、权限拒绝次数。",
    ]
    rows = []
    for b in BOARDS:
        obs = [data[b + "-" + c]["observation"] for c in NAMES]
        dma = obs[2]["snapshots"][-1]
        rows.append((LABEL[b], len(obs[0]["events"]), obs[0]["delta"]["rounds"],
                     obs[1]["delta"]["after_stop"], obs[2]["delta"]["pulse"],
                     dma["success"], dma["timeouts"], dma["denied"],
                     obs[4]["delta"]["completed_tx"], obs[5]["delta"]["timeouts"]))
    table(out, "板 异常数 隔离轮次 停用后通信 心跳 DMA完成 DMA超时 DMA拒绝 分步发送 ADC超时", rows)
    out += [
        "dma_recovery 在 USART2 TX、无引脚、关闭数据缓存的配置中，"
        "检查两次暂停与继续、工作线程 UDF、三次清理、第 4 代重新取得资源、忙状态、"
        "超时后的再提交及持续心跳。见[断言](../../tests/hardware/guard.py)和"
        "[设备端用例](../../tests/hardware/stand/lifecycle/dma_worker.c)。"
        "它覆盖了已观测的软件返回、所有权和进展，未独立测量每一时刻的外设 FIFO、引脚或总线上的最后一笔写。"
        "故障时物理传输不可逆的场景须单独验证。",
        "",
        "io_trace 使用内部 USART2，确认发送、空接收和拒绝计数。F407 另含内部 SPI1 分步事务。"
        "adc_trace 检查内部参考电压、超时、定时器回绕与越权拒绝。内部回环不覆盖外部器件或电气时序。",
        "",
        "## 独立预算计时器",
        "",
        "每组使用两级余额，以实际 TIM5 计数为单位重算。超额为结算时超过本次授权的部分。"
        "样本判据是超额小于半个 tick、线程和应用均发生过停止、没有合并节拍。"
        "这只检验指定负载的结算行为。Δ 的物理上界仍未知。"
    ]
    rows = []
    for b in BOARDS:
        for c in CLOCKS:
            row = data[b + "-" + c]
            s = row["observation"]["trace"]["summary"]
            hz = row["rates"]["budget_hz"]
            high = s["observed_peak_excess"]
            rows.append((LABEL[b], c[-3:].upper(), row["rates"]["cpu_hz"] // 1000000,
                         hz // 1000000, row["image"]["timer"]["unit_counts"], s["thread_stop_events"],
                         s["app_stop_events"], s["switch_gap_max"], high, f"{high * 1e6/hz:.3f}"))
    table(out, "板 时钟 CPU/MHz 计数/MHz 计数/tick 线程停止 应用停止 切换间隙峰值 超额峰值 标称折算µs", rows)
    out += [
        "## 屏蔽、调度和故障恢复",
        "",
        "下列均为各镜像内的 TIM5 计数峰值。无调用显示 —。屏蔽入口和出口之间的插桩不能覆盖边缘指令、"
        "全部硬件等待或所有中断干扰。外设列指已记录的外部 IRQ 处理区段，不含从引脚变化到处理入口的时间。"
        "节拍延后来自周期时基记录。不能把任一列当成最大不可抢占时间的证明。"
    ]
    masks, intervals = [], []
    for b in BOARDS:
        for c in CLOCKS + NAMES[3:]:
            row = data[b + "-" + c]
            s = row["observation"]["trace"]["summary"]
            cols = [LABEL[b], c, row["rates"]["budget_hz"] // 1000000]
            for role in ("svc", "pendsv", "systick", "compare", "external", "fault"):
                m = s["masked"][role]
                cols.append(m["peak"] if m["calls"] else "—")
            masks.append((*cols, s["wall_delay_peak"]))
            if c not in CLOCKS:
                def peak(key):
                    return s[key]["maximum"] if s[key] else "—"
                intervals.append((LABEL[b], c, s["complete_frames"], s["first_dispatch_period_error"]["count"],
                                  peak("first_dispatch_period_error"), peak("fault_to_peer"), peak("fault_to_worker")))
    table(out, "板 工况 MHz SVC PendSV SysTick 比较 外设 故障 节拍延后", masks)
    out.append("相邻完整帧的首次分派相隔时间与标称帧长的绝对差还受就绪状态影响。故障时点取故障区间结算，"
               "终点取对应应用首次分派。每个持锁镜像只有一次故障。重建时间包含整帧停用、显式重启与等待窗口。")
    table(out, "板 工况 完整帧 间隔数 首次分派间隔误差 到对端 到重建线程", intervals)
    out += [
        "持锁用例另核对等待 7 tick 的超时行为、互斥移交、消息拒绝和心跳进展。"
        "缺少从实际故障边沿到处理入口的硬件上界，也没有由本次测量推出的任意应用 CPU 最小供应量。",
        "",
        "## 未纳入计算的观察",
        "",
        "本表重新采用[三板 ADC 和 F407 分步通信实测](../../tests/acceptance/validation/device-reruns.json)，"
        "其他 20 项按制品一致复用。下列早期异常始终绑定原镜像。另见[本次 F407 未提交与在线错误读数](../../tests/acceptance/validation/device-observations.json)，"
        "两次都来自无追踪的 adc_window，未计入本表。", "",
        "G474 records 1 次、adc_trace 2 次暂停观察发生在提交标记为零时。"
        "这是快照不完整的证据，不能据此判定被测应用出错。H743 io_trace 第二次暂停超时，"
        "OpenOCD 同时记录 Cortex-M7 erratum 3092511 处理。具体原因未知，与历史长测计数回退分开处理。"
        "四次操作失败均保留，样本 UNKNOWN。重新读取相同 ELF，records 取得两组相互推进的完整观察，其余各一组。",
        "",
        "## 重放",
        "",
        "运行 `python tests/acceptance/protection_runs.py --check --negative`。"
        "此命令重新构造配置、解析记录、核对报告并对篡改样本做反例测试，不打开探针。"
        "原始短测记录按输入和制品归档。若变更配置、编译器、代码或器件，按当前索引确认是否适用。",
        "",
        "[空间和恢复](../../tests/acceptance/validation/guard-core.json) · "
        "[I/O](../../tests/acceptance/validation/guard-io.json) · "
        "[F407 ADC](../../tests/acceptance/validation/adc-f407.json) · "
        "[M4](../../tests/acceptance/validation/clock-m4.json) · "
        "[M7](../../tests/acceptance/validation/clock-m7.json) · "
        "[无效读数](../../tests/acceptance/validation/guard-incidents.json)"
    ]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--negative", action="store_true")
    args = parser.parse_args()
    records, incidents = inputs()
    text = render(records, incidents)
    if args.negative:
        reject_changes(records, incidents)
        print("PASS six rejection tests")
    if args.write:
        REPORT.write_text(text, encoding="utf8", newline="\n")
    if args.check:
        require(REPORT.read_text("utf8") == text, "stale Protected report")
    print("PASS 24 guarded observations, 7680 intervals and 4 historical rejected operations")
