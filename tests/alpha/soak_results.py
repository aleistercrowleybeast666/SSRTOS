"""Independent monitoring intervals. Offline only. Archive original decisions, including UNKNOWN."""
import argparse
from copy import deepcopy
from pathlib import Path
from statistics import median

import alpha_support as c
from alpha_support import require
import audit_can
import four_soak as soak
import monitor_book as book
import night
import soak_can

ARCHIVE = c.RECORDS / "soak-night.json"
REPORT = c.HERE / "NIGHT.md"
ORDER = ("H7", "F4-A", "F4-B", "F4-C")
SCHEMA = "ssrtos-overnight-1"


def ranges(rows, missing):
    """Maximal runs of consecutive usable observation groups. Never join across a gap."""
    spans = []
    for g in rows:
        i = g["index"]
        if i in missing:
            continue
        if not spans or spans[-1][1] != i-1:
            spans.append([i, i])
        else:
            spans[-1][1] = i
    return spans


def spacing(rows, spans):
    """Compare scheduled work with host elapsed time only inside adjacent usable groups."""
    residuals = []
    for start, end in spans:
        for i in range(start, end):
            a, b = rows[i], rows[i+1]
            require(a["index"] == i and b["index"] == i+1
                    and min(a.get("valid", 0), b.get("valid", 0)) >= 2, "missing adjacent group")
            host = b["elapsed_ms"] - a["elapsed_ms"]
            work = 80 * (b["last"][6] - a["last"][6])
            require(host > 0 and work > 0, "nonpositive comparison span")
            residuals.append(work - host)
    if not residuals:
        return None
    return dict(count=len(residuals), negative=sum(d < 0 for d in residuals),
                minimum=min(residuals), median=median(residuals), maximum=max(residuals))


def rejected_examples(board, points):
    """Replay the first preserved rejection per group. Never impute the other rejected packets."""
    import adc_path
    marker = int(c.read(adc_path.DATA)["substituted_value"], 16)
    require(marker == 0x080001d1, "changed independent reference")
    hz = night.mix.profile(board).counter
    header = night.diag.plan(board)["magic"]
    result = dict(reference=hex(marker), examples=0, wrong_ledger=0, open_commit=0, other=0,
                  matched_examples=0, matched_words=0, endpoints=0, matched_endpoints=0)
    for row in points:
        if "error" in row:
            continue
        if row["valid"]:
            for key in ("first", "last") if row["valid"] > 1 else ("first",):
                result["endpoints"] += 1
                result["matched_endpoints"] += int(marker in row[key])
        if not row["rejected"]:
            continue
        sample = row["example_rejected"]
        require(isinstance(sample, list) and all(type(x) is int and 0 <= x < 2**32 for x in sample),
                "invalid rejected word")
        result["examples"] += 1
        result["matched_examples"] += int(marker in sample)
        result["matched_words"] += sample.count(marker)
        if len(sample) != 39:
            result["other"] += 1
        elif sample[0] != header or not sample[1] or sample[2] != sample[1] ^ 0xffffffff:
            result["wrong_ledger"] += 1
        else:
            r = dict(zip(night.FIELDS, sample[3:], strict=True))
            try:
                night.parse(sample[3:], hz)
            except ValueError:
                if (r["magic"] == 0x53534d58 and r["failure"] == 0 and r["rounds"] >= 9 and
                        (r["commit"] != r["rounds"] or r["end_commit"] != r["rounds"])):
                    result["open_commit"] += 1
                else:
                    result["other"] += 1
            else:
                raise ValueError("accepted packet presented as a rejected example")
    require(result["examples"] == sum(result[k] for k in ("wrong_ledger", "open_commit", "other")),
            "unclassified rejection")
    return result


def counters(item, cpu):
    board = item["profile"]
    start, end = (night.validate_stop(board, item[k][board]) for k in ("start", "finish"))
    rows = item["samples"][board]
    missing = {it["index"] for it in cpu["gaps"]}
    spans = ranges(rows, missing)
    require(sum(b-a+1 for a, b in spans) == cpu["usable"], "gaps crossed")
    issued = sum(1 for g in rows if "valid" in g)
    require(issued*64 == cpu["good"] + cpu["rejected"], "lost acquisition failures")
    previous = start["syscall_peak"]
    changes = 0
    for g in rows:
        if g.get("valid", 0):
            for bound in ("first", "last"):
                value = night.parse(g[bound][3:], cpu["counter_hz"])["syscall_peak"]
                require(value >= previous, "supervisor SVC peak regressed")
                changes += int(value > previous)
                previous = value
    require(end["syscall_peak"] >= previous > 0, "invalid SVC peak")
    changes += int(end["syscall_peak"] > previous)
    # This is a sampled thread charge counter, not CPU availability for another app.
    wraps = end["counts_high"] - start["counts_high"]
    require(cpu["supervisor_counts"] == wraps * 2**32 + end["counts_low"] - start["counts_low"],
            "64-bit charge reconstruction")
    first, last = item["start"][board], item["finish"][board]
    return dict(spans=spans, adjacent_ms=spacing(rows, spans), examples=rejected_examples(board, rows),
                failed_reads=len(rows)-issued, charge_low_wraps=wraps,
                final_boot=last["ledger"][1], start_boot=first["ledger"][1],
                max_svc_us=round(1_000_000 * end["syscall_peak"]/cpu["counter_hz"], 3),
                observed_peak_changes=changes,
                recovery_ms={k: 2*end[k+"_recovery"] for k in ("first", "last", "max")},
                last_fault={k: end[k] for k in ("kind", "fault_generation", "fault_tick", "pc", "sp", "status")},
                start_stack={k: start[k] for k in soak.STACKS})


def bus_deltas(items, stats):
    changes = {}
    details = ("busy", "errors", "bad", "duplicate", "gaps", "backwards")
    for label, totals in stats.items():
        row = soak_can.stream(items[label], label)
        lo, hi = totals["interior"]["indices"]
        frames = [(i, r) for _, i, r in row["frames"] if lo <= i <= hi]
        require(len(frames) == totals["interior"]["groups"], "CAN group count")
        altered = []
        for (i, x), (j, y) in zip(frames, frames[1:]):
            delta = soak_can.diff(x, y)
            flags = {k: delta[k] for k in details if delta[k]}
            if flags or j != i+1:
                altered.append(dict(left=i, right=j, flags=flags))
        require(all(sum(p["flags"].get(k, 0) for p in altered) == totals["interior"]["increments"][k]
                    for k in details), "unaccounted CAN differences")
        changes[label] = altered
    return changes


def summarize(packed, *, pilot=False):
    restored = {site: book.restore(v) for site, v in packed.items()}
    wanted = set(soak_can.ROLES) if pilot else set(ORDER)
    seconds, spacing = (135, 30) if pilot else (43200, 300)
    require(restored.keys() == wanted, "incomplete set of intervals")
    items = {k: v["interval"] for k, v in restored.items()}
    # Never feed a modified or reduced set of samples into CPU acceptance.
    cpus = {k: soak.analyze(v, k, seconds, spacing) for k, v in restored.items()}
    for site, cpu in cpus.items():
        cpu.update(counters(items[site], cpu))
    view, bus, audit = audit_can.examine(items)
    return dict(cpu=cpus, can=bus, can_audit=audit, can_changes=bus_deltas(view, bus))


def collect(root):
    packed = {k: book.pack(root / book.STAGE[k] / k) for k in ORDER}
    return dict(schema=SCHEMA, sdk=c.identity(c.lineage.current()), history=book.PIN,
                pilot=c.digest(soak.PILOT), intervals=packed, summary=summarize(packed))


def check(data):
    history = book.load_history()
    require(data["schema"] == SCHEMA and data["history"] == book.PIN and data["pilot"] == c.digest(soak.PILOT)
            and data["sdk"] == c.identity(c.lineage.current()) and data["intervals"].keys() == set(ORDER),
            "incorrect run set or parent")
    defect = audit_can.read_incident()
    first_bad = data["intervals"][defect["site"]]
    require(first_bad["events"][0]["sample"]["elf"] == defect["firmware"] and
            [e["sample"] for e in first_bad["events"] if e["phase"] == "live"
             and e["sample"]["index"] == defect["observed"]["index"]] == [defect["observed"]],
            "the original CAN observation must remain in the raw log")
    for site, value in data["intervals"].items():
        events = value["events"]
        board = soak.BOARDS[site]
        require(value["meta"]["instance"] == site and events[0]["sample"]["instance"] == site,
                "two different site bindings")
        if site == "F4-C":
            old = history["records"]["long2-C/F4-C"]["events"]
            require(events[0] == old[0] and events[0]["phase"] == "installed"
                    and c.replay.utc(old[-1]["utc"]) < c.replay.utc(events[1]["sample"]["utc"])
                    and not any(r["sample"]["commanded_reset"] for r in events if r["phase"] == "halt"),
                    "old C interval was reused")
        else:
            require(events[0]["phase"] == "program"
                    and sum(r["sample"]["commanded_reset"] for r in events if r["phase"] == "halt") == 1,
                    "wrong pre-test reset history")
        require(value["meta"]["bindings"].keys() == {board}, "unexpected board")
    expected = summarize(data["intervals"])
    require(data["summary"] == expected, "result does not follow from original checkpoints")
    return expected


CAN_COLUMNS = (("attempted", "尝试"), ("accepted", "入邮箱"), ("received", "收到"),
               ("busy", "忙"), ("errors", "驱动错误"), ("bad", "校验错误"),
               ("duplicate", "重复"), ("gaps", "序号缺口"), ("backwards", "倒退"))


def bus_row(label, values=None):
    fields = [name if values is None else str(values[key]) for key, name in CAN_COLUMNS]
    return "|" + "|".join([label, *fields]) + "|"


def report(summary):
    cpus, bus = summary["cpu"], summary["can"]
    lines = ["# 四板持续运行与外部 CAN", "",
             "[原始日志和复算结果](results/soak-night.json) · [判据](MONITOR.md) · [启动历史](results/soak-history.json) · [复算](soak_results.py)", "",
             "每板按主机单调时钟运行 43,200 s，计划 144 组、每组 64 次。表中时间为 UTC，换算北京时间加 8 小时。"
             "开始和结束来自单独的停核检查，耗时用未计入终点读回的主机时钟。"
             "设备的 40 tick 帧按 500 Hz 换算为标称 80 ms。正式通过还要求至少 539,988 轮、每组均可用、"
             "启动记录不变、完整 ELF 读回和负载自检。任何诊断汇总都不能改变原判定。", "",
             "|板|开始 UTC|结束 UTC|主机 ms|有效组|进展轮数|距门槛缺少|原判定|",
             "|---|---|---|---:|---:|---:|---:|---|"]
    for site in ORDER:
        r = cpus[site]
        reason = (" · " + r["reason"]) if r["reason"] else ""
        lines.append(f'|{site}|{r["begin"]}|{r["end"]}|{r["host_ms"]}|{r["usable"]}/{r["group_count"]}|'
                     f'{r["delta"]["rounds"]}|{r["round_deficit"]}|**{r["status"]}**{reason}|')
    lines += ["", "## 观测完整性", "",
              "|板|启动计数|复位标志|可用分组号，含两端|通过 / 拒绝的采样|采集错误组|最大间隔 ms|时长差 ppm|",
              "|---|---:|---|---|---|---:|---:|---:|"]
    for site in ORDER:
        r = cpus[site]
        spans = "、".join(str(x) if x == y else f"{x}–{y}" for x, y in r["spans"])
        lines.append(f'|{site}|{r["start_boot"]} → {r["final_boot"]}|{r["flags"]}|{spans}|{r["good"]} / '
                     f'{r["rejected"]}|{r["failed_reads"]}|{r["max_usable_spacing_ms"]}|{r["relative_ppm"]:+d}|')
    lines += ["", "采集错误组没有拿到完整批次，不计入单次通过或拒绝数。时长差取首末可用在线组最后有效轮的"
              "标称时间减去主机间隔，再除以主机间隔。它含采样位置、调试干扰和两套时钟误差，不能据此判断晶振精度。"
              "跨缺口的起止差只说明两次读数的增量，不能作为连续运行时长。启动计数仅限保留区所属的本次上电周期。"]
    for site in ORDER:
        for issue in cpus[site]["gaps"]:
            lines.append(f'* {site} 第 {issue["index"]} 组，{issue["utc"]}，{issue["reason"]}。')
    lines += ["", "### 在线读回的拒绝样本", "",
              "每组仅存首个拒绝包和该组全量摘要。先分出启动标记或计数冗余不符，再检查报告提交字与轮数。"
              "后两列独立统计是否包含 [C09 对照](results/adc-path.json)的替代值 `0x080001d1`。"
              "有效包只看保留下来的首末端点。整组读失败时没有拒绝包可检。", "",
              "|板|首个拒绝包数|启动字段不符|提交不齐|其他|含该值的拒绝包 / 字数|含该值的有效端点 / 已存端点|",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for site in ORDER:
        r = cpus[site]["examples"]
        lines.append(f'|{site}|{r["examples"]}|{r["wrong_ledger"]}|{r["open_commit"]}|{r["other"]}|'
                     f'{r["matched_examples"]} / {r["matched_words"]}|{r["matched_endpoints"]} / {r["endpoints"]}|')
    lines += ["", "提交不齐与读到写入中的报告相容，启动字段不符也可能是采集错误。"
              "该字值相同只能作为排查线索，不足以推断失败来源、全部拒绝包的分布或板上执行过的指令。"
              "没有修补样本或据此改变验收结论。", "", "### 相邻进度差", "",
              "每对相邻可用组取末次有效轮号的差乘以 80 ms，减去主机单调时钟的组间隔。"
              "负值表示按标称帧长折算的进度落后于主机。只统计原组号相邻的两点，跨缺口不计。"
              "每组内采样位置、传输耗时和相对时钟偏差均会影响结果，表中数值不可用来校正通过门槛。", "",
              "|板|比较次数|负值次数|最小 ms|中位 ms|最大 ms|",
              "|---|---:|---:|---:|---:|---:|"]
    for site in ORDER:
        a = cpus[site]["adjacent_ms"]
        values = [a[k] for k in ("count", "negative", "minimum", "median", "maximum")] if a else [0, 0, "—", "—", "—"]
        lines.append("|" + site + "|" + "|".join(map(str, values)) + "|")
    lines += ["", "## 故障与资源", "",
              "|板|注入异常|超预算停止|重启|心跳|日志覆盖|漏期计数|恢复首 / 末 / 峰值 ms|",
              "|---|---:|---:|---:|---:|---:|---:|---|"]
    for site in ORDER:
        r = cpus[site]
        d, m = r["delta"], r["recovery_ms"]
        lines.append(f'|{site}|{d["faults"]}|{d["budgets"]}|{d["restarts"]}|{d["pulses"]}|{d["log_overwrites"]}'
                     f'|{r["missed"]}|{m["first"]} / {m["last"]} / {m["max"]}|')
    lines += ["", "|板|工作线程余栈 B|监督线程余栈 B|监督线程计费低字回绕|监督应用 SVC 峰值（计数 / μs）|诊断 ELF 前 12 位|",
              "|---|---:|---:|---:|---|---|"]
    for site in ORDER:
        r = cpus[site]
        first, last = r["start_stack"], r["stack_free_bytes"]
        lines.append(f'|{site}|{first["worker_free"]} → {last["worker_free"]}|'
                     f'{first["supervisor_free"]} → {last["supervisor_free"]}|{r["charge_low_wraps"]}|'
                     f'{r["svc_peak_counts"]} / {r["max_svc_us"]:.3f}|`{r["elf"][:12]}`|')
    lines += ["", "F407 PLL 96 MHz、TIM5 48 MHz。H743 PLL 128 MHz、TIM5 64 MHz。栈为填充值扫描，"
              "故障恢复、漏期和峰值含预热。监督线程累计数的低字回绕与硬件计数器回绕分开。"
              "计费峰值不含全部上下文开销，不能当作 WCET、任意应用的 CPU 保障或对所有泄漏的排除证明。"
              "注入异常、预算停止、重启、心跳和覆盖次数为两端增量，日志主动覆盖是测试的一部分。", "",
              "### 末次故障现场", "",
              "以下为混合负载在终点保留的最后一条事件。实验安排了未定义指令与超预算停止。"
              "保存的 PC、SP 仅对应本次诊断 ELF。应用代数与板级启动计数分开。", "",
              "|板|运行前控制复位|事件类型|代数|tick|PC|SP|状态|",
              "|---|---|---:|---:|---:|---|---|---|"]
    for site in ORDER:
        r = cpus[site]
        event = r["last_fault"]
        reset = "是" if r["commanded_before"] else "否"
        lines.append(f'|{site}|{reset}|{event["kind"]}|{event["fault_generation"]}|{event["fault_tick"]}|'
                     f'`{event["pc"]:#010x}`|`{event["sp"]:#010x}`|`{event["status"]:#010x}`|')
    lines += ["", "## 双 F407 外部 CAN1，500 kbit/s", "",
              bus_row("板及区间"),
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for site in ("F4-A", "F4-B"):
        row = bus[site]
        for name, values in (("整段", row["full"]), ("中段", row["interior"]["increments"])):
            lines.append(bus_row(site + " " + name, values))
    lines += ["", "整段包括两端错开启动和终点采集。中段在双方有效在线观察的共同时间内选各自原始样本，不插值。"
              "入邮箱不证明总线已确认或对方应用已收到。序号缺口是计数器增量，不能用它单独确定物理丢帧原因。"]
    if not summary["can_audit"]["complete"]:
        lines += ["", "**CAN 连续性 UNKNOWN。** 原始记录的复核存在缺口。表中累计差值仅用于排查，"
                  "没有用邻近读数替补缺口。CPU 和 CAN 的快照及判据相互独立。"]
    for site in ("F4-A", "F4-B"):
        v = bus[site]["interior"]
        lines.append(f'* {site} 中段第 {v["indices"][0]}–{v["indices"][1]} 组，{v["begin"]} 至 {v["end"]}。'
                     f'缺少有效 CAN 组号为 {bus[site]["missing"] or "无"}。')
        for incident in summary["can_audit"]["invalid"][site]:
            fields = "、".join(incident["endpoints"])
            clue = "".join(f'{side} 中 {len(names)} 个字段为 0x080001d1（{", ".join(names)}）。'
                           for side, names in incident["repeated"].items() if names)
            lines.append(f'  * 第 {incident["index"]} 组，{incident["utc"]}，{fields} 快照不满足计数关系，'
                         f'整组 CAN 观察无效。{clue}')
    lines += ["", "连续性判据与外部总线分别复算。H743 这个诊断版本的结果不能关闭旧版计数回退的根因调查。"
              "使用 `python tests/alpha/soak_results.py --replay` 检查记录与报告。"]
    return "\n".join(lines) + "\n"


def exercise():
    # Use distinct sentinels. Real simultaneous zero counters can conceal shifted columns.
    values = dict(attempted=31, accepted=24, busy=5, errors=2, received=20, bad=3, duplicate=1, gaps=8, backwards=4)
    require(set(values) == set(soak_can.TOTALS)
            and bus_row("板及区间") == "|板及区间|尝试|入邮箱|收到|忙|驱动错误|校验错误|重复|序号缺口|倒退|"
            and bus_row("X", values) == "|X|31|24|20|5|2|3|1|8|4|", "mislabelled CAN columns")
    rows = c.read(soak.PILOT)
    for run in rows.values():
        item = run["interval"]
        board = item["profile"]
        group = deepcopy(item["samples"][board][0])
        group.update(rejected=1, example_rejected=group["first"])
        try:
            rejected_examples(board, [group])
        except ValueError as exc:
            require(str(exc) == "accepted packet presented as a rejected example", "unexpected rejection")
        else:
            raise ValueError("substituted valid packet")
        damaged = group["first"].copy()
        group["example_rejected"] = damaged
        damaged[4] = 0
        require(rejected_examples(board, [group])["open_commit"] == 1, "uncommitted packet")
        damaged[0] = 0x080001d1
        result = rejected_examples(board, [group])
        require(result["wrong_ledger"] == result["matched_examples"] == 1 and result["open_commit"] == 0,
                "first rejection precedence")
    # Only an exercise of extraction and reporting, never a long verdict.
    for key, rec in rows.items():
        m = soak.analyze(rec, key, 135, 30)
        metrics = counters(rec["interval"], m)
        require(metrics["spans"] == [[0, 4]] and metrics["charge_low_wraps"] >= 0,
                "unexpected pilot ranges")
    frames = [dict(index=i, valid=2, last=[0]*6 + [3750*i], elapsed_ms=300000*i + i*(i-3)) for i in range(8)]
    for mask in range(256):
        missing = {i for i in range(8) if mask & (1 << i)}
        found = ranges(frames, missing)
        require([i for a, b in found for i in range(a, b+1)] == [i for i in range(8) if i not in missing]
                and all(b+1 < x for (_, b), (x, _) in zip(found, found[1:])), "filled a gap")
        deltas = [2-2*i for i in range(7) if {i, i+1}.isdisjoint(missing)]
        expected = (dict(count=len(deltas), negative=sum(v < 0 for v in deltas), minimum=min(deltas),
                         median=median(deltas), maximum=max(deltas)) if deltas else None)
        require(spacing(frames, found) == expected, "unexpected adjacent progress")
    items = {k: r["interval"] for k, r in rows.items()}
    bus = soak_can.pair(items)
    require(all(not v for v in bus_deltas(items, bus).values()), "pilot changed")
    broken = deepcopy(bus)
    broken["F4-A"]["interior"]["increments"]["gaps"] += 1
    try:
        bus_deltas(items, broken)
    except ValueError:
        return
    raise ValueError("unexplained CAN gap accepted")


if __name__ == "__main__":
    cmd = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cmd.add_mutually_exclusive_group()
    mode.add_argument("--collect", type=Path, help="root of completed, private acquisition logs")
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--compare-pilot", type=Path)
    cmd.add_argument("--stage", type=Path, help="new non-public output folder")
    args = cmd.parse_args()
    require(bool(args.collect) == bool(args.stage), "choose collect and stage together")
    exercise()
    print("PASS original pilot, 256 observation masks and unexplained CAN count rejection")
    if args.compare_pilot:
        packed = {k: book.pack(args.compare_pilot / k) for k in soak_can.ROLES}
        require(summarize(packed, pilot=True)["cpu"].keys() == set(soak_can.ROLES), "incorrect pair")
    if args.collect or args.replay:
        data = collect(args.collect) if args.collect else c.read(ARCHIVE)
        stats = check(data)
        if args.stage:
            args.stage.mkdir(exist_ok=False, parents=True)
            c.write_new(args.stage / ARCHIVE.name, data)
            (args.stage / REPORT.name).write_text(report(stats), encoding="utf8", newline="\n")
        else:
            require(REPORT.read_bytes() == report(stats).encode("utf8"), "changed report")
        print("REPLAY", {k: v["status"] for k, v in stats["cpu"].items()})
