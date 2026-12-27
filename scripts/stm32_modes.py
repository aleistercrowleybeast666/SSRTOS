"""Build/check the offline STM32 starter index without a CubeMX installation.

The CLI recomputes capability. Only an individually built entry gets a link
record. A grouping key never conveys hardware status or device grants.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess

import stm32_observations
import stm32_reference_view

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "tests/engineering"
DOC = ROOT / "docs/STM32_MODES.html"
HISTORY = "tests/acceptance/checkpoints/B3.json"
BOARDS = {
    "STM32F407VET6": ("f407ve-quota", "STM32F407VET6"),
    "STM32G474RET6": ("g474rc-quota", "STM32G474RCT6"),
    "STM32H743ZIT6": ("h743zi-quota", "STM32H743ZIT6"),
}
KEYS = ("unavailable", "standard_only", "protected_capable", "protected_board_verified")
CPUS = ("cortex-m0plus", "cortex-m3", "cortex-m4", "cortex-m7", "cortex-m33")


def require(fact, message):
    if not fact:
        raise ValueError(message)


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) and value != "0" * 64


def load_record(name, script):
    record = json.loads((LAB / (name + ".json")).read_bytes())
    require(record["schema"] == 1 and record["physical"] == "NOT RUN" and
            record["test"] == sha(LAB / (script + ".py")) and
            digest(record["cli"]) and digest(record["verifier"]), name + " provenance")
    return record


def history(row, runs):
    m = row["part"]
    c = row["classification"]
    h = c["historical_reference"]
    require(c["current_board"] == "UNKNOWN", m + " inherited a physical verdict")
    if m not in BOARDS:
        require(h is None and c["key"] != KEYS[3], m + " unexpected historical claim")
        return
    name, model = BOARDS[m]
    require(c["key"] == KEYS[3] and h and h["hardware"] == m and h["compiled_as"] == model and
            h["source"] == HISTORY and h["run"] == name and h["applies_to_current_board"] is False,
            m + " incorrect board or historical configuration")
    r = runs[name]
    prog, obs, wrap = r["program"], r["observation"], r["wrap"]
    require(digest(h["elf_sha256"]) and h["elf_sha256"] == prog["elf"] == obs["elf"] == wrap["elf"] and
            prog["model"] == obs["model"] == wrap["model"] == model and
            prog["mode"] == obs["mode"] == "Protected" and prog["artifact"] == obs["result"] == "PASS" and
            prog["verified"] is True and obs["matched_elf"] is True and
            prog["board"] == obs["board"] == model + "@SWD-HSI", m + " mismatched Protected observation")


def catalogue(stock, table, runs):
    index, counts = {}, Counter()
    approved = table["stm32_modes"]
    require(stock["source"] == "embedded" and stock["database"] == approved["database"],
            "wrong catalog source")
    for row in stock["matches"]:
        part = row["part"]
        c = row["classification"]
        k = c["key"]
        require(part not in index and k in KEYS and c["standard_possible"] is (k != KEYS[0]) and
                c["protected_possible"] is (k in KEYS[2:]), part + " invalid class")
        if c["protected_possible"]:
            require(row["cpu"] in CPUS and c["blocker"] is None and row["compare"] and
                    row["budget_timer"][1] == row["compare"][6] < row["irq_count"] and
                    c["protected_template"] in ("protected_small", "protected_app"),
                    part + " missing port data")
        else:
            require(c["blocker"] and c["protected_template"] is None, part + " unclear rejection")
        history(row, runs)
        counts[k] += 1
        index[part] = row
    require(counts == stock["totals"] and stock["count"] == len(index) == approved["count"] and
            set(BOARDS) <= index.keys(), "incomplete catalog")
    for key in KEYS:
        require(sorted(approved["classes"][key]) ==
                sorted(k for k, r in index.items() if r["classification"]["key"] == key),
                key + " disagrees with docs/stm32-support.json")
    return index


def layout(row):
    return [row["family"], row["cpu"], row["fpu"], row["rust_target"], row["clock_hz"], row["compare"],
            min(row["code_bytes"], 131072), row["ram_bytes"], row["irq_count"],
            row["classification"]["protected_template"], row["part"][:9] if row["native"] else "reset",
            row["secondary_condition"]]


def representatives(record, index):
    require(record["selection"] == "layout" and record["incomplete"] == [], "partial run")
    mapping = {}
    for item in record["results"]:
        part = item["built"]
        r = index[part]
        cpu = r["cpu"]
        words = {"cortex-m0plus": 6, "cortex-m33": 8}.get(cpu, 0)
        binding = True if not r["native"] or words == 6 else None
        require(item["members"][0] == part and item["status"] == "PASS" and
                item["layout"] == layout(r) and item["template"] == r["classification"]["protected_template"]
                and item["native"] == r["native"] and item["family"] == r["family"],
                part + " invalid representative")
        require(item["vectors_rejected"] is True and item["binding_rejected"] is binding and
                item["mpu_words_rejected"] == words and item["guard"] == (256 if words == 6 else 32),
                part + " missing compare or MPU checks")
        require(item["tick"] > 0 and item["unit_counts"] * item["tick"] == r["clock_hz"] == item["cpu_hz"]
                and item["model_checks"] > 0 and min(item["stack_user_capacity"]) > 0 and
                0 < item["flash"] <= r["code_bytes"] and 16384 < item["ram"] <= r["ram_bytes"] and
                all(digest(item[k]) for k in ("elf", "binary", "hardware", "system")),
                part + " invalid image or configuration")
        for member in item["members"]:
            ref = index[member]
            require(member not in mapping and ref["classification"]["protected_possible"] and
                    layout(ref) == item["layout"], member + " duplicate or incompatible membership")
            mapping[member] = part
    require(set(mapping) == {p for p, r in index.items() if r["classification"]["protected_possible"]},
            "incomplete Protected grouping")
    for name in (*BOARDS, "STM32G474RCT6"):
        require(mapping[name] == name, name + " must have its own build")
    return mapping


def limits(receipt, index):
    expected = Counter()
    for r in index.values():
        c = r["classification"]
        if c["protected_possible"]:
            continue
        code = "SS203" if not c["standard_possible"] else "SS015" if r["native"] else "SS407"
        for tpl in ("minimal", "protected_small", "protected_app"):
            if tpl != "minimal" or not c["standard_possible"]:
                expected[c["blocker"], tpl, code] += 1
    got = {(r["reason"], r["template"], r["code"]): r["count"] for r in receipt["rejected"]}
    require(len(got) == len(receipt["rejected"]) and expected == got, "rejected starter mismatch")
    require([r["mcu"] for r in receipt["links"]] == ["STM32G071C6T6", "STM32G431C6T6"],
            "missing link ceilings")
    for r in receipt["links"]:
        require(r["configuration"] == "PASS" and r["build"] == "FAIL" and r["code"] == "SS503" and
                r["field"] == "flash_bytes" and r["layout"]["mcu"] == r["mcu"] and
                r["layout"]["flash_nominal"] == r["layout"]["flash_limit"] == 32768 and
                r["layout"]["kernel_flash"] == 28672, "wrong 32 KiB boundary")
    return sum(got.values())


def proxy_matrix(first, retry):
    machines = {"STM32G0B1RET6": "mps2-an385", "STM32F207ZGT6": "mps2-an385",
                "STM32L496RGT6": "mps2-an386", "STM32F746ZGT6": "mps2-an500",
                "STM32H563ZIT6": "mps2-an505"}
    counts = {"protected_timing": 0, "protected_memory": 4, "protected_access": 1, "protected_recovery": 3}
    expected = {(m, e) for m in machines for e in counts}
    require(first["incomplete"] == [["STM32H563ZIT6", "protected_timing"]] and retry["incomplete"] == []
            and len(retry["results"]) == 1 and len(retry["previous"]) == 2, "lost initial failure")
    row = retry["results"][0]
    require([row["mcu"], row["example"]] == first["incomplete"][0] and
            all(p["code"] == "SS507" and p["status"] == "FAIL" and p["elf"] == row["elf"]
                for p in retry["previous"]), "timed replay mismatch")
    for row in first["results"] + retry["results"]:
        m, ex = row["mcu"], row["example"]
        require((m, ex) in expected and row["status"] == "PASS" and row["machine"] == machines[m] and
                row["model_checks"] > 0 and digest(row["elf"]), m + " wrong proxy")
        expected.remove((m, ex))
        thumb1 = m.startswith("STM32G0")
        faults = [3 if thumb1 else 6] * counts[ex]
        if not thumb1 and ex == "protected_memory":
            faults = [4, 4, 6, 6 if machines[m] == "mps2-an505" else 4]
        require(row["faults"] == faults and row["guard"] == (256 if thumb1 else 32),
                m + " wrong exception or stack guard")
    require(not expected, "missing CPU proxy cases")
    return len(machines) * len(counts)


def physical_plans(guard):
    """Offline pin-free builds. Only a historical quota run can supply board status."""
    rc, re_part = "STM32G474RCT6", "STM32G474RET6"
    wanted = {(rc, "quota")}
    wanted.update((re_part, case) for case in
                  ("memory", "timing", "quota", "access", "recovery", "lifecycle", "records"))
    require(guard["relabelled_history_rejected"] is True and guard["physical"] == "NOT RUN",
            "invalid board boundary")
    quotas = {}
    for row in guard["results"]:
        part, name = row["mcu"], row["case"]
        timer = row["timer"]
        require((part, name) in wanted and row["status"] == "PASS" and row["negative_controls"] == 5 and
                0 < row["flash"] <= 131072 and 0 < row["ram"] <= 96 * 1024 and row["checks"] > 0 and
                all(digest(row[k]) for k in ("elf", "binary", "hardware", "system")),
                part + " incomplete offline plan")
        require(timer == {"billing": "dispatch intervals", "forced_compare_vector": True,
                          "hardware_status": "UNKNOWN", "irq": 50, "proven_stop_bound": None,
                          "source": "TIM5_CH1", "unit_counts": 32000},
                part + " incorrect or unmeasured timer")
        wanted.remove((part, name))
        if name == "quota":
            quotas[part] = row
    require(not wanted and quotas[rc]["hardware"] != quotas[re_part]["hardware"] and
            quotas[rc]["system"] == quotas[re_part]["system"], "G474 identity or quotas differ")
    return quotas[rc]


def reinspection(replay, builds, quota):
    require(replay["schema"] == 1 and replay["physical"] == "NOT RUN" and replay["repeated_original"] is True
            and replay["test"] == sha(LAB / "port_recheck.py")
            and replay["ledger"] == sha(LAB / "protected-layouts.json")
            and replay["original_verifier"] == builds["verifier"] and digest(replay["verifier"]),
            "unmatched comparison run")
    checked = replay["results"]
    changed = 0
    require(checked.keys() == {row["built"] for row in builds["results"]}, "missing inspected image")
    for image in builds["results"]:
        name = image["built"]
        item = checked[name]
        omitted = image["native"] and image["layout"][1] != "cortex-m0plus"
        require(item["elf"] == image["elf"] and item["bin"] == image["binary"] and
                all(digest(item[k]) for k in ("before", "after", "hex")) and
                (item["before"] != item["after"]) == omitted, name + " unexpected verifier difference")
        changed += omitted
    case = replay["quota"]
    require(changed == replay["omitted_null"] and case["mcu"] == quota["mcu"] and
            case["case"] == "bench_quota" and case["elf"] == quota["elf"] and
            case["bin"] == quota["binary"] and case["old_guard"] == "FAIL" and
            case["new_guard"] == "PASS" and case["before"] != case["after"] and
            all(digest(case[k]) for k in ("before", "after", "hex")),
            "missing native quota correction")
    return changed


def portable(kit, stock):
    require(kit["schema"] == 1 and kit["status"] == "PASS" and kit["physical"] == "NOT RUN"
            and kit["source"] == "embedded" and kit["totals"] == stock["totals"]
            and kit["database"] == stock["database"] and digest(kit["cli"])
            and re.fullmatch("[a-f0-9]{40}", kit["git"]) and digest(kit["ordered_project_digest"])
            and kit["test"] == sha(LAB / "portable_modes.py"), "unmatched kit report")
    templates = Counter()
    for row in stock["matches"]:
        c = row["classification"]
        if c["standard_possible"]:
            templates["minimal"] += 1
        if c["protected_template"]:
            templates[c["protected_template"]] += 1
    require(kit["templates"] == templates and kit["created"] == {
        "Standard": templates["minimal"], "Protected": templates["protected_app"] + templates["protected_small"]
    }, "unmatched starter counts")


def linked_orders(record, source, index, assignment):
    """Check the additional ordered archive summary without inheriting same-layout passes."""
    frozen = json.loads((LAB/"port-night-preflight.json").read_bytes())
    layout = {r["built"]: r for r in source["results"]}
    expected = set(assignment)-set(layout)
    require(record["schema"] == 1 and record["physical"] == "NOT RUN" and
            record["inputs"] == dict(schema=1, sdk=frozen["current"], cli=frozen["cli"]["ss.exe"],
                                      verifier=frozen["cli"]["ss-verify.exe"],
                                      test=sha(LAB/"protected_orders.py"), runner=sha(LAB/"protected_ports.py"),
                                      caller=sha(LAB/"tier_b_lab.py"), mutations=sha(ROOT/"tests/host/image_check.py"),
                                      layouts=sha(LAB/"protected-layouts.json"), recheck=sha(LAB/"port-recheck.json")),
            "different order runner, verifier, or SDK")
    fields = ["built", "hardware", "system", "elf", "binary", "model_checks", "flash", "ram",
              "vectors_rejected", "binding_rejected", "mpu_words_rejected"]
    require(record["fields"] == fields and record["requested"] == len(expected) == 1602, "order matrix shape")
    rows = {}
    seen = {k: {x[k] for x in layout.values()} for k in ("hardware", "system", "elf", "binary")}
    for values in record["results"]:
        require(len(values) == len(fields), "order column mismatch")
        r = dict(zip(fields, values, strict=True))
        part = r["built"]
        require(part in expected and part not in rows, "duplicate, out-of-scope or reused order")
        shape = layout[assignment[part]]
        require(r["vectors_rejected"] is True and r["binding_rejected"] is shape["binding_rejected"]
                and type(r["mpu_words_rejected"]) is int and r["mpu_words_rejected"] == shape["mpu_words_rejected"]
                and type(r["model_checks"]) is int and r["model_checks"] == shape["model_checks"],
                part + " missing model or control evidence")
        require(type(r["flash"]) is int and type(r["ram"]) is int and
                0 < r["flash"] <= index[part]["code_bytes"] and 16384 < r["ram"] <= index[part]["ram_bytes"],
                part + " invalid footprint")
        for k, used in seen.items():
            require(digest(r[k]) and r[k] not in used, part + " invalid or repeated " + k)
            used.add(r[k])
        rows[part] = r
    require(list(rows) == sorted(rows) and record["missing"] == sorted(expected-set(rows)), "wrong coverage")
    for item in record["retained_failures"]:
        require(item["part"] in expected and item["phase"] == "build_or_inspect" and digest(item["archive"]),
                "invalid failure record")
    complete = not record["missing"] and not record["retained_failures"]
    require(record["status"] == ("PASS" if complete else "UNKNOWN"), "unearned aggregate verdict")
    return rows


def render(stock, index, builds, assignment, commit, additional, reuse):
    definitions, ids, parts, prior = [], {}, [], {}
    for ref, row in sorted(index.items()):
        c = row["classification"]
        timer, irq = row.get("budget_timer") or ("", 0)
        definition = (min(2, KEYS.index(c["key"])), row["family"][5:], row["cpu"][7:].upper(),
                      row["package"], row["code_bytes"] // 1024, row["ram_bytes"] // 1024,
                      row.get("clock_hz", 0), row["native"], c["protected_template"],
                      c["blocker"], timer if c["protected_possible"] else None, irq,
                      row.get("secondary_condition"))
        if definition not in ids:
            ids[definition] = len(definitions)
            definitions.append(definition)
        parts.append((ref, ids[definition], assignment.get(ref)))
        if c["historical_reference"]:
            h = c["historical_reference"]
            prior[ref] = [h["compiled_as"], h["run"], h["elf_sha256"]]
    receipts = {r["built"]: [r["flash"], r["ram"], r["model_checks"], r["guard"],
                            r["stack_user_capacity"], r["tick"], r["elf"]] for r in builds}
    # Per-order rows only expose fields checked on each archive. Stack
    # capacity and tick remain labeled by their representative when shared.
    orders = {k: [v["flash"], v["ram"], v["model_checks"], v["elf"]] for k, v in additional.items()}
    data = json.dumps(dict(db=stock["database"], git=commit, parts=parts, definitions=definitions,
                           prior=prior, builds=receipts, orders=orders, reuse=reuse, measured=stm32_observations.measured()), separators=(",", ":"), ensure_ascii=True)
    template = Path(__file__).with_suffix(".html").read_text("utf8")
    require(template.count("<!--STM32_DATA-->") == 1, "missing data block")
    return template.replace("<!--STM32_DATA-->", data.replace("<", "\\u003c"))


def starter_table(stock, index, representatives, additional, ledger):
    """Show selector totals separately from exact, independently linked starters."""
    direct = {r["built"]: r for r in representatives}
    require(not direct.keys() & additional.keys(), "duplicate starter build")
    direct.update(additional)
    eligible = {p for p, r in index.items() if r["classification"]["protected_possible"]}
    require(set(direct) <= eligible and eligible - direct.keys() == set(ledger["missing"]),
            "missing or out-of-scope images")
    for key in ("hardware", "system", "elf", "binary"):
        require(len({r[key] for r in direct.values()}) == len(direct), "duplicate " + key)
    family = {}
    processors = {}
    for part, row in index.items():
        family.setdefault(row["family"][5:], []).append(part)
        if part in eligible:
            processors.setdefault(row["cpu"], []).append(part)
    def closed(parts):
        return sum(p in direct for p in parts)
    def summary(name, parts):
        counts = Counter(index[p]["classification"]["key"] for p in parts)
        values = [counts[KEYS[0]], counts[KEYS[1]], counts[KEYS[2]] + counts[KEYS[3]], counts[KEYS[3]]]
        return f"| {name} | {len(parts):,} | " + " | ".join(f"{n:,}" for n in values) + f" | {closed(parts):,} |"
    def spread(items, key):
        if not items:
            return "—"
        values = [r[key] for r in items]
        low, high = min(values), max(values)
        return f"{low:,}" if low == high else f"{low:,}–{high:,}"
    lines = [
        "# STM32 运行能力与 Protected 起步镜像", "",
        f"内置目录 {stock['database']}，共 {len(index):,} 条 Cortex-M 引用。先按系列选择，再到[离线选型页](STM32_MODES.html)查具体订货号。型号中的小写 x 只占等级位。",
        "",
        "三种运行能力互斥。后两列为独立的证据计数，同一型号可同时有两种记录。实板记录只计[原配置的计费实验](../tests/acceptance/checkpoints/B3.json)，同型号多块板只计一次。最后一列单独统计该料号有独立配置和镜像的 Protected 起步工程，不能当作实板数。", "",
        "| 系列 | 目录 | 无法搭载 | 仅 Standard | Standard + Protected | 有实板记录 | 独立链接 |",
        "|---|---:|---:|---:|---:|---:|---:|",
        *(summary(name, parts) for name, parts in sorted(family.items())),
        summary("合计", index), "",
        "## 按处理器查看已链接镜像", "",
        f"[代表构建](../tests/engineering/protected-layouts.json) {len(representatives):,} 份，[逐料号补充构建](../tests/engineering/protected-orders.json) {len(additional):,} 份。共 {len(direct):,} / {len(eligible):,}。补充批次 {ledger['status']}，缺 {len(ledger['missing']):,} 份，保留 {len(ledger['retained_failures'])} 条失败记录。统计不以同组镜像补缺。",
        "",
        "| 处理器 | 可选 Protected | 其中紧凑模板 | 独立链接 | Flash 编程字节 | RAM 使用或预留字节 | 每个镜像的模型检查数 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for cpu in CPUS:
        parts = processors.get(cpu, [])
        items = [direct[p] for p in parts if p in direct]
        small = sum(index[p]["classification"]["protected_template"] == "protected_small" for p in parts)
        name = "Cortex-" + cpu[7:].upper().replace("PLUS", "+")
        sizes = " | ".join(spread(items, key) for key in ("flash", "ram", "model_checks"))
        lines.append(f"| {name} | {len(parts):,} | {small:,} | {len(items):,} | {sizes} |")
    lines += [
        "",
        "范围只覆盖本表已链接的 O0、禁 LTO 起步镜像。Flash 计编程段，RAM 含静态预留和栈。地址空洞、分区对齐和授权限制仍需在项目内复核。模型检查不证明硬件时限。",
        "",
        "通用适配和原生 C071、G071 的 Protected 起步范围限复位时钟、单核、MPU、预算计时器与内核服务。[移植条件](PROTECTED_PORTS.md)列出启动、外设与容量限制。[历史原生构建](STM32_SUPPORT.md)、[F407 观测](../tests/alpha/PORT_NIGHT.md)和 [G474 应用通道](../tests/alpha/G474_APPLICATION.md)各有独立条件与记录。",
        "",
        "在匹配的 SDK 中运行 `python scripts/stm32_modes.py --check` 复核本表和离线页。", "",
    ]
    return "\n".join(lines)


def evidence_index(direct, reuse):
    # Generated only after rechecking starter receipts, the exact target list
    # and all four device image groups. Never infer a match from a prefix.
    grouped = {p for p, row in reuse.items() if row[2] and row[6] and row[9] == 4}
    require(grouped <= direct.keys(), "device group missing an independent starter")
    rows = ["// Generated by scripts/stm32_modes.py from checked archive records.",
            "// Reference entries only. No current project or physical claims."]
    for label, members in (("LINKED", direct), ("GROUPED", grouped)):
        rows.append(f"pub const {label}: &[&str] = &[")
        rows.extend(f'    "{p}",' for p in sorted(members))
        rows.append("];")
    return "\n".join(rows) + "\n"


def check_badges(stock, direct, reuse):
    modes, flags = Counter(), Counter()
    for row in stock["matches"]:
        c, p = row["classification"], row["part"]
        mode = "standard_protected" if c["protected_possible"] else c["key"]
        r = reuse.get(p)
        expected = [key for key, yes in (
            ("starter", c["standard_possible"]), ("linked", p in direct),
            ("grouped", r and r[2] and r[6] and r[9] == 4), ("board", p in BOARDS)
        ) if yes]
        require(c.get("capability") == mode and c.get("evidence") == expected and
                c.get("evidence_reference") == (p if expected else None),
                p + " capability or historical evidence mismatch")
        modes[mode] += 1
        flags.update(expected)
    require(stock.get("capability_totals") == modes and stock.get("evidence_totals") == flags,
            "inconsistent mode and evidence totals")


def check(cli, refresh=False):
    stock = json.loads(subprocess.check_output([cli, "stm32", "modes", "--json"], cwd=ROOT))["data"]
    table = json.loads((ROOT / "docs/stm32-support.json").read_bytes())
    index = catalogue(stock, table, json.loads((ROOT / HISTORY).read_bytes())["runs"])
    files = [
        load_record("protected-layouts", "protected_ports"),
        load_record("protected-limits", "protected_limits"),
        load_record("protected-proxies", "protected_proxies"),
        load_record("h563-host-wait", "protected_proxies"),
        load_record("g474-guard", "g474_guard"),
    ]
    for doc in files:
        require(doc["db"]["sha256"] == table["input_index"]["sha256"] and
                doc["db"]["version"] == stock["database"], "wrong database")
    images, failures, first, retry, guard = files
    quota = physical_plans(guard)
    changes = reinspection(json.loads((LAB / "port-recheck.json").read_bytes()), images, quota)
    mapping = representatives(images, index)
    extra = json.loads((LAB/"protected-orders.json").read_bytes())
    additional = linked_orders(extra, images, index, mapping)
    rejected = limits(failures, index)
    proxies = proxy_matrix(first, retry)
    kit = json.loads((LAB / "portable-modes.json").read_bytes())
    portable(kit, stock)
    print("Checked", len(index), "references,", len(mapping), "Protected members,",
          len(images["results"]), "linked representatives,", len(additional), "additional builds,",
          changes, "native reports adjusted,",
          len(guard["results"]), "G474 plans,", rejected, "rejections,",
          proxies, "proxy cases incl. replay,", len(BOARDS), "historical references")
    direct = {r["built"]: r for r in images["results"]}
    reuse, scope, groups = stm32_reference_view.summary(index, table, {**direct, **additional})
    linked = {**direct, **additional}
    if not refresh or "capability_totals" in stock:
        check_badges(stock, linked, reuse)
    return {ROOT / "tools/cli/src/stm32/evidence.rs": evidence_index(linked, reuse),
            DOC: render(stock, index, images["results"], mapping, kit["git"], additional, reuse),
            ROOT / "docs/STM32_REFERENCE.md": scope,
            ROOT / "docs/STM32_BINARIES.md": groups,
            ROOT / "docs/STM32_STARTERS.md": starter_table(stock, index, images["results"], additional, extra)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    task = p.add_mutually_exclusive_group(required=True)
    task.add_argument("--check", action="store_true")
    task.add_argument("--write", action="store_true")
    p.add_argument("--cli", type=Path)
    args = p.parse_args()
    cli = args.cli or next((ROOT / n for n in ("target/debug/ss.exe", "target/debug/ss", "dist/ss.exe")
                           if (ROOT / n).is_file()), None)
    require(cli is not None, "build ss-cli first or pass --cli")
    for file, content in check(cli.resolve(strict=True), args.write).items():
        if args.write:
            file.write_text(content, encoding="utf8", newline="\n")
        require(file.read_text("utf8") == content, f"outdated STM32 catalog {file.name}")
    print("PASS offline catalog. No hardware run or release.")


if __name__ == "__main__":
    main()
