"""Alpha C03/C12. Observations, explicit assumptions and finite-trace proofs have separate scopes."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import alpha_support as c
from alpha_support import identity, require
import alpha_delta
import edge_check
import mixed
import pll
import retest
import measured
import protection_runs
import trace_certificates as cert

LEAN = c.RECORDS / "trace-lean.json"
OUTPUT = c.RECORDS / "timing.json"
REPORT = c.ROOT / "docs/acceptance/ALPHA_TIMING.md"


def current():
    previous, incidents = protection_runs.inputs()
    updates = c.read(c.RECORDS / "retest.json")
    builds, changed = retest.check(updates)
    workloads = {key: updates["runs"].get(key, prior) for key, prior in previous.items()}
    for key, run in workloads.items():
        name = key.removesuffix("-hsi")
        require((name in changed) == (key in updates["runs"]), "wrong hardware source")
        c.board_delta.same_receipt(name, builds["runs"][name], builds["extra"][name], run)
    require(protection_runs.check(workloads, incidents) == 7680, "missing SSBT1 workload")
    return workloads, builds


def trace_inputs(rows):
    traces = {k: ("alpha-retest", r["program"]["elf"], r["observation"]["trace"])
              for k, r in rows.items() if k.endswith(("-io_trace", "-adc_trace"))}
    require(set(traces) == {b + "-" + case for b in c.BOARDS for case in ("adc_trace", "io_trace")},
            "six changed trace groups expected")
    return traces


def proofs(rows, prove=False):
    traces = trace_inputs(rows)
    result = c.read(LEAN)
    require(result["schema"] == cert.SCHEMA and result["sources"] == cert.describe(cert.SOURCES)
            and result["axioms"] == list(cert.AXIOMS) and result["negative_controls"] == 15
            and result["hardware_bound"] == result["machine_proof"] == "UNKNOWN"
            and "4.19.0" in result["lean"] and result["runs"].keys() == traces.keys(), "trace scope changed")
    for key, (stage, elf, trace) in traces.items():
        require(result["runs"][key] == dict(stage=stage, elf=elf, status="PASS",
                **cert.certificate(key, trace)[2]), "invalid trace projection " + key)
    if prove:
        with TemporaryDirectory() as folder:
            require(cert.prove(traces, Path(folder).resolve()) == result, "Lean recheck differs")
    return dict(checked_rows=sum(row["rows"] for row in result["runs"].values()),
                period_terms=sum(row["terms"] for row in result["runs"].values()),
                artifact=c.digest(LEAN), physical_bound=None, machine_refinement=None)


def margins(cfg, jitter=0, block=0, irq=0, overhead=0, high=0):
    """Synchronous single-release model. Jitter is a loss of the leading part of this job's deadline."""
    k, app = cfg["kernel"], cfg["apps"][0]
    frame = k["frame_ticks"]
    tasks = sorted(app["threads"], key=lambda t: t["priority"])
    require(len(cfg["apps"]) == 1 and frame == 40 and k["tick_hz"] == 500 and
            all(t["period_ticks"] == t["replenish_ticks"] == frame for t in tasks) and
            all(type(n) is int and n >= 0 for n in (jitter, block, irq, overhead, high)),
            "outside single-release profile")
    slots = [0] * frame
    for window in cfg["windows"]:
        require(window["app"] == app["name"], "unexpected owner")
        for i in range(window["start_ticks"], window["start_ticks"]+window["length_ticks"]):
            require(0 <= i < frame and slots[i] == 0, "overlap")
            slots[i] = 1
    hp = 0
    rows = []
    for i, task in enumerate(tasks):
        length = task["deadline_ticks"] - jitter
        require(0 < length < frame, "unsupported deadline")
        gross = [sum(slots[(t+j) % frame] for j in range(length)) for t in range(frame)]
        # Preserve the project's conservative two-frame reservation even if
        # the worst supply phase happens to be inside one frame.
        reserve = 2 * (k["irq_bound_ticks"] + irq + k["overhead_ticks"] + overhead)
        net = min(gross) - reserve
        blocking = app["max_block_ticks"] + block
        cost = task["wcet_ticks"] + (high if not i else 0)
        demand = cost + hp + blocking
        rows.append(dict(task=task["entry"], gross=min(gross), phases=gross, reserve=reserve, net=net,
                         cost=cost, hp=hp, blocking=blocking, demand=demand, deadline=task["deadline_ticks"],
                         ticks_left=net-demand, thread_slack=task["budget_ticks"]-cost,
                         app_slack=app["budget_ticks"]-hp-cost))
        hp += cost
    return rows


def schedule(board, row):
    files, hw, cfg = measured.project(board, "jobs")
    report = row["analysis"]
    measured.conditional(report, files, hw, cfg)
    require(row["source"]["project"] == files, "project mismatch")
    model = margins(cfg)
    for m, ref, observed in zip(model, report["timing"]["rows"], row["observation"]["grouped"], strict=True):
        require(m["task"] == ref["entry"] and m["net"] == ref["net_supply_if_stated_bounds_hold"]
                and m["demand"] == ref["known_demand_ticks"] and m["gross"] == ref["gross_supply_ticks"]
                and min(m["ticks_left"], m["thread_slack"], m["app_slack"]) >= 0, "unsupported schedule")
        m["sample_cycles"] = observed["elapsed_cycles"]
        m["maximum_svc_body"] = observed["largest_syscall_body"]["maximum"]
    stress = {field: [m["ticks_left"] for m in margins(cfg, **{field: 1})]
              for field in ("jitter", "block", "irq", "overhead", "high")}
    require(all(values[1] < 0 for values in stress.values()), "missing shortfall sensitivity")
    lat = report["latency"]
    cost = lat["declared"]
    floor = cost["min_cpu_hz"]
    low = floor * 9 // 10
    counterexample = (lat["stop_cycles"] * 10**9 + low - 1)//low
    require(counterexample > cost["stop_limit_ns"] >= lat["stop_ns"], "frequency sensitivity lost")
    return dict(elf=row["program"]["elf"], tasks=model, sensitivity=stress, minimum_hz=floor,
                model_stop_ns=lat["stop_ns"], assumed_limit_ns=cost["stop_limit_ns"],
                ns_left=cost["stop_limit_ns"] - lat["stop_ns"], slower_hz=low, slower_ns=counterexample,
                conditional_only=True, unconditional_supply=None, implementation_upper_bound=None)


def generate(prove=False):
    workload, builds = current()
    certs = proofs(workload, prove)
    observed = c.read(measured.RESULTS)
    measured.check(observed)
    bench = c.read(pll.RESULT)
    pll.review(bench, False)
    experiments = edge_check.validate(c.read(edge_check.RESULTS))
    stress = mixed.metrics(c.read(c.RECORDS / "mixed-pll.json"))
    boards = {}
    for b in c.BOARDS:
        case = {}
        for label in ("jobs", "latency"):
            key = b+"-"+label
            sample = observed["current"][key]
            c.board_delta.same_receipt(key, builds["runs"][key], builds["extra"][key], sample)
            case[label] = sample
        clocks = {}
        for name in ("adc_trace", "lock_trace", "io_trace", "quota-hsi", "quota-pll"):
            r = workload[b+"-"+name]
            t = r["observation"]["trace"]
            clocks[name] = dict(elf=r["program"]["elf"], summary=t["summary"],
                                raw=identity(t), budget_hz=r["rates"]["budget_hz"])
        rates = case["latency"]["rates"]
        notify = edge_check.stats([q[3] for q in case["latency"]["observation"]["samples"]], rates["cpu_hz"])
        require(notify["n"] == 256 and notify["counts"]["maximum"] ==
                case["latency"]["observation"]["metrics"]["notify"]["max"], "IPC sample mismatch")
        boards[b] = dict(edges=experiments[b], traces=clocks, scenario=stress[b],
                         ipc=dict(elf=case["latency"]["program"]["elf"], **notify),
                         standard=dict(elf=bench[b]["program"]["elf"], cpu=bench[b]["rates"]["cpu_hz"],
                                       stats=bench[b]["observation"]["summary"]),
                         model=schedule(b, case["jobs"]))
    return dict(schema="alpha-timing-v1", sdk=identity(builds["sdk"]), lean=certs, boards=boards,
                C03="UNKNOWN", C12="UNKNOWN", WCET=None)


def render(data):
    boards = data["boards"]
    out = [
        "# Alpha 实时测量、服务供应与余量",
        "",
        "[矩阵](MATRIX.md) · [原始索引与统计](../../tests/alpha/results/timing.json) · "
        "[混合负载](../../tests/alpha/MONITOR.md) · [采集与分析程序](../../tests/alpha/timing.py)",
        "",
        "C03 和 C12 仍为 **UNKNOWN**。下面是八项工程观测和单独的条件分析。"
        "没有把观测峰值、输入假定或模型证明作为物理保证。"
        "凡使用寄存器频率换算，单位按所列配置，不含外部频率校准。",
        "",
        "## 八项观测",
        "",
        "每格左侧为原始计数，右侧为 μs。第 8 行列的是观测最小值，其余为最大值。"
        "同一列来自多份不同 ELF，不能将不同工况直接相加或按内核型号排序。",
        "",
        "| 项目与打点区间 | F407 | G474 | H743 |",
        "|---|---:|---:|---:|",
    ]

    def cell(value, rate):
        return f"{value} / {value * 1e6 / rate:.3f}"

    def table(b):
        r = boards[b]
        e, s, ipc = r["edges"], r["standard"], r["ipc"]
        hz = e["frequency"]
        mask = max(x["peak"] for k, x in e["mask"].items() if k != "boot")
        return [
            cell(s["stats"]["switch"]["cycles"]["maximum"], s["cpu"]),
            cell(e["irq"]["counts"]["maximum"], hz),
            cell(mask, hz),
            cell(ipc["counts"]["maximum"], ipc["counter_hz"]),
            cell(e["debit"]["counts"]["maximum"], hz),
            cell(max(i["counts"]["maximum"] for i in e["first_dispatch"]), hz),
            cell(r["scenario"]["stop"]["max_recovery"], 500),
            cell(e["overload"]["counts"]["minimum"], hz),
        ]

    names = ["1. 切换内核区段，DWT", "2. TIM5 比较匹配至 IRQ 首次读 CNT",
             "3. 运行期屏蔽采样区间，TIM5", "4. 通知发送前至等待线程返回，SysTick",
             "5. 授额到期至结算打点，TIM5", "6. 窗口起点至首次分派计费，TIM5",
             "7. 故障 tick 至看到新代脉冲，tick", "8. 过载窗口实际计费最小值，TIM5"]
    for cells in zip(names, *(table(b) for b in c.BOARDS), strict=True):
        out.append("| " + " | ".join(cells) + " |")
    out += [
        "",
        "1. [Standard，PLL 144/120/160 MHz](../../tests/alpha/results/pll.json)，"
        "各 32 次启动各 32 个 SSC1 样本，计量区段包含选择等内核工作，未包住完整异常入口和返回。"
        "H743 另有指令缓存对照。分位数采用最近秩，重复启动产生强相关，不能外推概率。",
        "2. [独立 Protected 插桩](../../tests/alpha/results/edges.json)为 HSI 驱动 PLL，"
        "CPU 96/80/128 MHz，TIM5 48/40/64 MHz。每板 24 个事件，核对 CCR1、CC1IF、CC1IE、"
        "IRQ 50 及已覆盖区间的实际授额。采样指令位于关中断及装载计数器地址之后。"
        "体现外设中断从比较事件到软件取样的路径，未测试外部引脚，不能代表任意中断源或优先级。",
        "3. 对 SVC、SysTick、PendSV、比较中断与故障分别在 PRIMASK 内打点。"
        "不含头尾指令、所有启动路径或其他设备 IRQ，不是所有不可抢占区间的硬上界。"
        "仪器改变被测执行时间。常规固件没有此记录区。",
        "4. [Standard HSI](../../tests/acceptance/validation/cycles.json) 16/16/64 MHz，"
        "1 kHz，256 次，包含唤醒及切换。另有队列、互斥量、通知及广播的调用体统计。",
        "5. 逐一重放 512 条计费区间的所有者、顺序、剩余授额和耗尽。"
        "只对实际耗尽的区间计算结束计数减开始计数再减授额。"
        "打点在结算入口，未计入此后全部清理或下个应用执行。",
        "6. 计时原点取自同一固件的 Wall 初始化。逐帧核对工作应用和监督应用在第 0、20 tick "
        "开始的窗口首次分派计费，排除启动帧和最后局部帧。误差包含调度与装载，未计入全部返回指令。",
        "7. [持续混合试验](../../tests/alpha/results/mixed-pll.json)中读取自启动以来的峰值，"
        "含等待帧、恢复和后继脉冲处理，2 ms 分辨率。软件超预算和 UDF 同时计入。"
        "启动以来的首末样本与峰值见下表，不能推断长时间趋势。",
        "8. 第四帧及之后每四帧一次的工作线程尝试连续运行到超预算。计费包括恢复尾段及部分异常处理，"
        "不能把最小观测计费或超额部分分配给用户计算。实际供应下界依赖负载和平台假设。",
        "",
        "| 平台 | 结算耗尽数 | 纳入的完整过载帧 | 首分派工作 / 监督最大 μs | 恢复首 / 末 / 最大 tick | 监督应用已见 SVC 峰值，计数 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for b in c.BOARDS:
        r = boards[b]
        e, job = r["edges"], r["scenario"]["stop"]
        a, z = (i["us"]["maximum"] for i in e["first_dispatch"])
        out.append(f"| {b} | {e['debit']['n']} | {e['overload']['n']} | {a:.3f} / {z:.3f} | "
                   f"{job['first_recovery']} / {job['last_recovery']} / {job['max_recovery']} | {job['syscall_peak']} |")
    out += [
        "",
        "## C12 同步双任务示例",
        "",
        "复用 [jobs 配置、声明与 32 次/线程观测](../../tests/acceptance/validation/cycles.json)。"
        "独立枚举全部 40 个起始相位。Standard，500 Hz，周期与补充周期 40 tick，"
        "窗口 [0,8)、[18,28)、[35,39)。只限无自挂起、无上一周期积压、每周期各释放一次、"
        "固定优先级、无释放抖动的假设。按可能涉及两帧，每帧保留 IRQ 与调度各 1 tick。"
        "净供应等于各相位最小窗口交集减保留量。需求包括一次阻塞和高优先级工作。"
        "时间成本与阻塞是输入，未从平均值反推。",
        "",
        "| 任务 | 期限 | 毛供应 | 净供应 | 需求（自身 + 干扰 + 阻塞） | 时间余量 | 线程预算减自身成本 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for t in boards["f407ve"]["model"]["tasks"]:
        out.append(f"| {t['task']} | {t['deadline']} | {t['gross']} | {t['net']} | "
                   f"{t['cost']} + {t['hp']} + {t['blocking']} | {t['ticks_left']} | {t['thread_slack']} |")
    out += [
        "",
        "单位均为 tick。应用预算 16，声明的两个任务成本合计 9。第二项余量为零。"
        "单独扣除 1 tick 可用期限作为释放延后、增加 1 tick 阻塞、每帧多 1 tick IRQ、"
        "每帧多 1 tick 调度开销或高优先级成本多 1 tick，第二项分别短缺 1、1、2、2、1 tick。"
        "这是假设变化的反例，不表示实板出现相应期限违例。更复杂的积压或抖动需重建分析。",
        "",
        "| 板 | 任务区间实测最大 CPU 周期 | 声明最低 Hz | 停止条件分析 ns | 距 4 ms 余量 ns | 最低频率再低 10% 的反例 ns |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for b in c.BOARDS:
        m = boards[b]["model"]
        costs = " / ".join(str(o["sample_cycles"]["maximum"]) for o in m["tasks"])
        out.append(f"| {b} | {costs} | {m['minimum_hz']} | {m['model_stop_ns']} | {m['ns_left']} | {m['slower_ns']} |")
    out += [
        "",
        "停止条件分析把 SysTick 的一周期减一与声明响应成本相加，再以最低 CPU 频率向上取整。"
        "该示例只验证算式，4 ms 硬件承诺仍缺干扰、总线、阻塞、编译后路径与频率前提。"
        "SSRTOS 负责窗口、预算扣账与强制停止机制。集成方负责真实负载的成本、频率、IRQ、"
        "阻塞及截止期。已声明承诺需逐个对照对应配置复验。",
        "",
        "## 证据核对",
        "",
        f"15 组 SSBT1 共 7,680 条记录。六组变更后的 ADC 与 I/O 轨迹共 {data['lean']['checked_rows']} 条，"
        f"复验 [Lean 有限轨迹投影](../../tests/alpha/results/trace-lean.json) 的 {data['lean']['period_terms']} "
        "个应用或线程周期项及 15 个负例。其余样本按配置与制品比对复用。"
        "投影检查计费数值关系，不证明传感器、二进制或处理器模型。"
        "`python tests/alpha/timing.py` 离线复算，附加 `--lean` 重跑六组证明。",
    ]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="first archival capture only")
    parser.add_argument("--report", action="store_true", help="regenerate Markdown from verified inputs")
    parser.add_argument("--lean", action="store_true", help="run the six Lean proofs")
    args = parser.parse_args()
    data = generate(args.lean)
    body = render(data)
    if args.save:
        c.write_new(OUTPUT, data)
    else:
        require(data == c.read(OUTPUT), "timing evidence changed")
    if args.report:
        REPORT.write_text(body, "utf8", newline="\n")
    else:
        require(body == REPORT.read_text("utf8"), "timing report stale")
    print("PASS timing results and assumption controls", data["lean"]["period_terms"])
