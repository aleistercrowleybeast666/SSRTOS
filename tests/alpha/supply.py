"""Conditional CPU and timing envelopes for the actual single-thread partitions.
No observed duration, thread quota or assumed frequency becomes a physical bound.
"""
import argparse
from copy import deepcopy

import alpha_support as c
from alpha_support import require
import diagnostic as diag
import field30
import four_soak
import lab_restore
import lab_twins
import measured
import night
import timing
import withdraw

RESULT = c.RECORDS / "supply.json"
REPORT = c.ROOT / "docs/acceptance/ALPHA_SUPPLY.md"
STRESS = ("jitter", "block", "irq", "overhead")


def interval(cfg, *, jitter=0, block=0, irq=0, overhead=0, charged=0):
    kernel = cfg["kernel"]
    frame = kernel["frame_ticks"]
    require(cfg["mode"] == "Protected" and kernel["mpu"] and kernel["enforce_permissions"]
            and type(frame) is int and 2 <= frame <= 500 and kernel["tick_hz"] in (500, 1000)
            and all(type(n) is int and 0 <= n <= frame for n in
                    (jitter, block, irq, overhead, charged, kernel["irq_bound_ticks"], kernel["overhead_ticks"]))
            and jitter < frame, "unsupported frame or cost")
    owners = {entry["name"] for entry in cfg["apps"]}
    require(len(owners) == len(cfg["apps"]) > 0, "ambiguous owners")
    slots = [None] * frame
    for win in cfg["windows"]:
        start, size = win["start_ticks"], win["length_ticks"]
        require(win["app"] in owners and 0 <= start < start+size <= frame
                and all(x is None for x in slots[start:start+size]), "unknown owner or overlapping window")
        slots[start:start+size] = [win["app"]] * size
    reserve = kernel["irq_bound_ticks"]+irq+kernel["overhead_ticks"]+overhead
    return {app["name"]: supply(app, slots, jitter, reserve, block, charged) for app in cfg["apps"]}


def supply(app, slots, jitter, reserve, block, charged):
    name, frame = app["name"], len(slots)
    require(len(app["threads"]) == 1 and name in slots and app["replenish_ticks"] == frame
            and 0 <= app["max_block_ticks"] <= frame, "not a single-thread partition")
    task, = app["threads"]
    limit, quota = app["budget_ticks"], task["budget_ticks"]
    require(task["period_ticks"] == task["deadline_ticks"] == task["replenish_ticks"] == frame
            and 0 < quota <= limit <= frame, "release and quota assumptions")
    prefix = [0]
    for owner in slots*2:
        prefix.append(prefix[-1]+int(owner == name))
    phases = []
    for offset in range(frame):
        left, right = offset + jitter, offset + frame
        gross = prefix[right] - prefix[left]
        affected = (right-1)//frame - left//frame + 1
        # Subtract all interference in each touched frame, even when some
        # of it could occur outside this app's own windows. No carry-in.
        net = max(0, gross - affected*reserve - app["max_block_ticks"] - block)
        phases.append([gross, affected, net])
    floor = min(p[2] for p in phases)
    phase = next(i for i, p in enumerate(phases) if p[2] == floor)
    billed = min(floor, quota, limit)
    return dict(window=slots.count(name), app_budget=limit, thread_budget=quota,
                reserve_per_frame=reserve, blocking=app["max_block_ticks"]+block,
                first_worst_phase=phase, aligned=phases[0][2], net=floor, window_margin=floor-quota,
                chargeable=billed, user_if_assumed=max(0, billed-charged), phases=c.identity(phases))


def profile(cfg):
    base = interval(cfg)
    for field in STRESS:
        changed = interval(cfg, **{field: 1})
        for name, row in base.items():
            require(changed[name]["net"] <= row["net"], "unexpected increase")
            row.setdefault("plus_one", {})[field] = changed[name]["window_margin"]
    taxed = interval(cfg, charged=1)
    for name, row in base.items():
        row["if_one_charged"] = taxed[name]["user_if_assumed"]
    return dict(hz=cfg["kernel"]["tick_hz"], frame=cfg["kernel"]["frame_ticks"],
                schedule=c.identity(cfg), apps=base, actual_user_supply=None, cost_bound=None)


def claim(cost):
    hz, cycles, limit = cost["minimum_hz"], cost["cycles"], cost["limit_ns"]
    require(all(type(v) is int and v > 0 for v in (hz, cycles, limit)), "invalid claim")
    billion = 10**9
    minimum = (cycles*billion+limit-1)//limit
    allowance = hz*limit//billion
    require((minimum-1)*limit < cycles*billion <= minimum*limit
            and allowance*billion <= hz*limit < (allowance+1)*billion, "incorrect rounding")
    return dict(cost, required_hz=minimum, headroom_cycles=allowance-cycles,
                stop_ns=(cycles*billion+hz-1)//hz, evidence_of_physical_bounds=False)


def claims():
    observations = c.read(measured.RESULTS)
    measured.check(observations)
    prior = c.read(timing.OUTPUT)["boards"]
    results = {}
    for board in c.BOARDS:
        job = observations["current"][board+"-jobs"]
        lat = job["analysis"]["latency"]
        assumptions = lat["declared"]
        values = claim(dict(minimum_hz=assumptions["min_cpu_hz"], cycles=lat["stop_cycles"],
                            limit_ns=assumptions["stop_limit_ns"]))
        model = prior[board]["model"]
        require(values["stop_ns"] == model["model_stop_ns"] and model["conditional_only"] is True
                and model["elf"] == job["program"]["elf"] and values["headroom_cycles"] >= 0
                and model["implementation_upper_bound"] is None and model["unconditional_supply"] is None,
                "different conditional commitment")
        results[board] = dict(values, elf=model["elf"], assumptions=c.identity(assumptions))
    return results


def cases():
    configs = {}
    previous = c.read(c.RECORDS / "mixed-pll.json")
    night.validate(previous)
    pilot = c.read(four_soak.PILOT)
    four_soak.replay(pilot, pilot=True)
    for label, trial in [(b, previous) for b in c.BOARDS] + [(k, v["interval"]) for k, v in pilot.items()]:
        board = trial.get("profile", label)
        _, _, cfg = diag.fixture_for(board, True, trial.get("duplex"))
        configs[label] = dict(profile(cfg), elf=trial["programs"][board]["elf"])
    media = c.read(c.RECORDS / "field30.json")
    field30.replay(media)
    for key, fixture in (("twins", c.describe(lab_twins.make)),
                         ("restore_a", c.describe(lab_restore.make, "f407ve")),
                         ("restore_h7", c.describe(lab_restore.make, "h743zi"))):
        files, _, cfg = fixture
        record = media["records"][key]
        require(record["source"]["project"] == files, "different service project")
        configs[key] = dict(profile(cfg), elf=record["program"]["elf"])
    for board, candidate in withdraw.load()["builds"].items():
        _, _, cfg = c.describe(withdraw.make, board)
        configs["read_"+board] = dict(profile(cfg), elf=candidate["elf"])
    return dict(schema="ssrtos-conditional-supply-1", profiles=configs, claims=claims(),
                execution_proof=None, hardware_bound=None)


def controls():
    _, _, cfg = diag.fixture_for("f407ve", True, "F4-A")
    trial = interval(cfg)
    require(all(row["net"] == 14 and row["aligned"] == 17 and row["chargeable"] == 13
                for row in trial.values()), "unexpected reference")
    count = 0
    for path, value in [(("mode",), "Standard"), (("kernel", "mpu"), False), (("kernel", "irq_bound_ticks"), -1),
                        (("kernel", "enforce_permissions"), False), (("kernel", "frame_ticks"), 0),
                        (("apps", 0, "name"), "supervisor"), (("apps", 1, "threads"), []),
                        (("apps", 1, "threads", 0, "replenish_ticks"), 41),
                        (("apps", 0, "threads", 0, "deadline_ticks"), 38),
                        (("apps", 0, "threads", 0, "budget_ticks"), 17),
                        (("apps", 1, "max_block_ticks"), -1), (("windows", 1, "start_ticks"), 10),
                        (("windows", 0, "app"), "unknown"), (("windows", 1, "length_ticks"), 21)]:
        mutated = deepcopy(cfg)
        obj = mutated
        for k in path[:-1]:
            obj = obj[k]
        obj[path[-1]] = value
        try:
            interval(mutated)
        except ValueError:
            count += 1
        else:
            raise AssertionError(str(path))
    # Compare prefix accounting with an independent tick-by-tick enumeration,
    # including a two-window split and loss of a whole application's slot.
    split = deepcopy(cfg)
    first, last = split["windows"]
    split["windows"] = [dict(first, length_ticks=8), dict(last, start_ticks=8),
                        dict(first, start_ticks=28, length_ticks=12)]
    checks = 0
    for test in (cfg, split):
        for late in range(40):
            actual = interval(test, jitter=late)
            for owner, row in actual.items():
                expected = []
                for p in range(40):
                    ticks = range(p+late, p+40)
                    gross = sum(w["start_ticks"] <= t % 40 < w["start_ticks"]+w["length_ticks"]
                                for t in ticks for w in test["windows"] if w["app"] == owner)
                    frames = len({t//40 for t in ticks})
                    expected.append([gross, frames, max(0, gross-frames*3)])
                require(row["phases"] == c.identity(expected), "phase disagreement")
                checks += len(expected)
    require(interval(cfg, irq=1)["supervisor"]["window_margin"] == -1
            and interval(cfg, charged=14)["worker"]["user_if_assumed"] == 0
            and interval(cfg, block=15)["worker"]["chargeable"] == 0, "hidden overload")
    for limit in (1, 8, 99991, 4_000_000):
        model = claim(dict(minimum_hz=15_000_000, cycles=55099, limit_ns=limit))
        require((model["headroom_cycles"] >= 0) == (model["stop_ns"] <= limit), "limit mismatch")
    print("PASS", count, "unsupported cases and", checks, "phase comparisons")


def render(data):
    text = [
        "# 时间窗口、干扰和预算余量",
        "",
        "[输入与结果](../../tests/alpha/results/supply.json) · [离线复算](../../tests/alpha/supply.py) · "
        "[八项测量](ALPHA_TIMING.md) · [混合负载](../../tests/alpha/MONITOR.md)",
        "",
        "下表回答一个有限问题。在假设的干扰和阻塞下，调度窗口是否容得下配置的线程预算？"
        "它没有证明应用一定有足够的执行时间。C12 仍为 UNKNOWN。表中数值均为整数 tick。",
        "",
        "## 前提和计算",
        "",
        "* 仅针对一个应用一个线程、周期等于帧长、补给周期和相对截止期均等于帧长的 Protected 配置。"
        "假设本次释放时额度完整，没有前序积压、其他同应用线程、额外停顿或跨期遗留阻塞。"
        "线程持续就绪，外设等待的时间不得算作 CPU 工作量。异常后尚未重新启动的应用不满足这些前提。",
        "* 对每个整数释放相位 p，在半开区间 [p + J, p + D) 逐项统计本应用窗口。D 是相对截止期，J 只延迟释放，截止点不后移。"
        "每个涉及的帧均扣足 1 tick 中断干扰和 2 tick 运行开销，再扣一次配置阻塞。本组声明阻塞均为 0。"
        "基准 J 为 0。相位枚举没有覆盖亚 tick 偏移，亚 tick 成本须向上取整或另行留足余量。",
        "* 对齐表示 p 为 0 的净窗口。取最小净窗口后减线程预算，得到表内余量。"
        "可计费额度最多为净窗口、应用预算、线程预算三者的最小值。若另有 1 tick 被计入预算但不能用于应用计算，"
        "则在上述额度内再扣去它。此项刻意保守，未假定配置中的开销均不计费。",
        "* 敏感性列依次给出单独增加 1 tick 释放抖动、阻塞、中断和运行开销后的余量。"
        "干扰和运行开销每帧扣除，跨两帧时会扣两次。负数表示分析已无法容纳完整线程额度，不能推断实板已经漏期。",
        "",
        "| 参考配置 | 应用 | 帧长 / Hz | 窗口 | 应用 / 线程预算 | 对齐 | 最小净窗口 | 余量 | 敏感性 | 另计费 1 后 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|---:|",
    ]
    labels = {"twins": "H743 TF + NOR", "restore_a": "A 写后还原", "restore_h7": "H7 写后还原",
              "read_f407ve": "A 读撤销", "read_h743zi": "H7 读撤销", "F4-A": "A 混合 CAN", "F4-B": "B 混合 CAN"}
    for key, case in data["profiles"].items():
        for name, row in case["apps"].items():
            variant = " / ".join(str(row["plus_one"][f]) for f in STRESS)
            text.append(f'| {labels.get(key, key)} | {name} | {case["frame"]} / {case["hz"]} | {row["window"]} | '
                        f'{row["app_budget"]} / {row["thread_budget"]} | {row["aligned"]} | {row["net"]} | '
                        f'{row["window_margin"]} | {variant} | {row["if_one_charged"]} |')
    text += [
        "",
        "每个配置都绑定工程指纹和 ELF。三板混合基线使用历史实测配置，A、B 使用双板预试。"
        "写后还原和双介质使用对应实板短测的配置。读撤销工程按制品检查，实际运行另列。"
        "不同身份的 ELF 不相互替代。窗口计算没有使用最大观测值作为输入。",
        "",
        "## 4 ms 条件声明的临界值",
        "",
        "只复算 jobs 示例的已声明成本合计。所需最低频率是总周期数除以 4 ms 向上取整。"
        "还能增加的周期为给定频率下 4 ms 的周期数向下取整后减原成本。"
        "再增加一个周期就会超出声明。计算假定总周期数不随频率改变。",
        "",
        "| 配置 | 成本周期 | 假定最低 Hz | 所需最低 Hz | 条件时间 ns | 还能增加的周期 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for board, row in data["claims"].items():
        text.append(f'| {board} | {row["cycles"]} | {row["minimum_hz"]} | {row["required_hz"]} | '
                    f'{row["stop_ns"]} | {row["headroom_cycles"]} |')
    text += [
        "",
        "SSRTOS 负责在对应配置中实施窗口、预算、抢占与故障处理，并公开计量点、构建参数和已知限制。"
        "集成方需要逐项确认最低有效频率、IRQ 到达密度、阻塞、内存争用、服务调用、最坏应用需求和可恢复状态。"
        "现有样本不足以保证这些假定。4 ms 仍不能作为通用或已兑现的硬件时限。",
        "",
        "在仓库根目录运行 `python tests/alpha/supply.py --negative`。"
        "另一个逐 tick 实现核对单窗和分窗共 6,400 个相位，14 个超出模型范围的配置须被拒绝。",
    ]
    return "\n".join(text)+"\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--negative", action="store_true")
    opt = parser.parse_args()
    result = cases()
    if opt.negative:
        controls()
    body = render(result)
    if opt.save:
        c.write_new(RESULT, result)
        REPORT.write_text(body, "utf8", newline="\n")
    else:
        require(result == c.read(RESULT) and REPORT.read_text("utf8") == body, "conditional analysis drift")
    print("PASS", len(result["profiles"]), "profiles and three conditional claims")
