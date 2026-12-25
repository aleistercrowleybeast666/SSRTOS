"""Join a new SDK build to archived board receipts without rewriting any receipt.

--collect reads existing verified builds, never probes. --check only uses the
published summary. --project checks a fresh build against one selected row.
"""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re

import baseline
import physical
import relocate
from baseline import ROOT, identity, replay, require
from physical import PUBLIC, digest

BUILDS = PUBLIC / "reference-builds.json"
CURRENT = PUBLIC / "board-changes.json"
TABLE = ROOT / "docs/acceptance/BOARD_CHANGES.md"
B = ("f407ve", "g474rc", "h743zi")
SRC_FIELDS = ("inputs", "commands", "toolchain", "kernel")
ROUTE = ("canonical", "substitutions", "rows")


def littlefs_receipts(rows):
    import demos
    fixture = demos.nor_fixture
    order = ["nor_map", *fixture.TRIALS]
    require(set(rows) == set(order), "missing littlefs test phase")
    last = None
    for case in order:
        test = rows[case]
        require(test["source"]["project"] == fixture.digests(case), "different NOR sources " + case)
        hw, system = (demos.template(case, name) for name in ("hardware", "system"))
        demos.validate(hw, system)
        physical.check(test, hw, system)
        program, obs = test["program"], test["observation"]
        require(last is None or last < replay.utc(program["observed_utc"]), "overlapping NOR steps")
        last = replay.utc(obs["observed_utc"])
        details = demos.replay(obs)
        require(details["status_bytes"] == [0, 2, 96], "unexpected NOR status")
        if case == "nor_map":
            require(details["blank_mask"] & 0xc0 == 0xc0, "both scratch sectors must be blank")
        else:
            require(details["offset"] == 0x6000 and details["region_bytes"] == 8192, "unexpected range")
    require(len({r["program"]["elf"] for r in rows.values()}) == len(rows), "different images required")
    require(all(len({r["program"][field] for r in rows.values()}) == 1
                for field in ("model", "cpuid", "idcode", "flash_kib_observed", "board")),
            "changed target")


def label_rows():
    """Keyed by actual board and workload. PLL and alternate layouts stay distinct."""
    import demos_live
    import measured

    blocks = {}

    def add(key, source, item):
        require(key not in blocks, "duplicate board trial " + key)
        blocks[key] = source, item

    for name in ("clock-m4", "clock-m7", "multiboard", "guard-core", "guard-io",
                 "adc-f407", "cycles", "display_demo", "storage_demo", "nor-scratch", "media"):
        if name == "nor-scratch":
            group = demos_live.scratch()
        elif name == "media":
            group = demos_live.media()
        else:
            group = replay.read(PUBLIC / (name + ".json"))
        if name == "multiboard":
            group = {k + "-multiboard": v for k, v in group.items()}
        elif name in ("display_demo", "storage_demo"):
            group = {("f407ve-" if name == "display_demo" else "h743zi-") + name: group}
        elif name == "cycles":
            group = group["current"]
        elif name in ("nor-scratch", "media"):
            group = {("h743zi-" if name == "nor-scratch" else "f407ve-") + k: v for k, v in group.items()}
        for k, v in group.items():
            add(k.removesuffix("-hsi") if k.endswith("-quota-hsi") else k, name, v)
    trials = replay.read(PUBLIC / "nor-littlefs.json")
    littlefs_receipts(trials)
    for case, row in trials.items():
        add("h743zi-" + case, "nor-littlefs", row)
    newest = replay.read(PUBLIC / "clock-current.json")
    require(set(newest) == {b + "-timer-pll" for b in B[:2]}, "missing M4 timer rechecks")
    for k, v in newest.items():
        prior = blocks[k][1]
        diff = v["relative_to_clock_m4"]
        require(diff["elf"] == prior["program"]["elf"] != v["program"]["elf"]
                and diff["bin"] == prior["bin"] != v["bin"]
                and v["program"]["config"] == prior["program"]["config"]
                and v["source"]["project"] == prior["source"]["project"]
                and v["source"]["normalized"] == prior["source"]["normalized"]
                and v["observation"]["observed_utc"] > prior["observation"]["observed_utc"],
                "missing earlier M4 run or unchanged ELF")
        physical.clock(k.split("-")[0], "timer", "pll", v)
        blocks[k] = "clock-current", v
    for key, (name, sample) in blocks.items():
        board, case = key.split("-", 1)
        if name in ("clock-m4", "clock-m7") and "-" in case:
            physical.clock(board, *case.split("-"), sample)
        elif name == "cycles" and case == "benchmark":
            measured.replay_one(sample, board, case)
        elif name in ("display_demo", "storage_demo", "multiboard"):
            demos_live.validate(board, "multiboard_demo" if name == "multiboard" else case, sample)
    return blocks


def directory(stage, key, group):
    root = stage.parent
    b, case = key.split("-", 1)
    if group in {"clock-m4", "clock-m7", "clock-current"}:
        return stage / ("pll" if case.endswith("-pll") else "hsi") / (b + "-" + case.split("-")[0])
    if group == "multiboard":
        return stage / key
    if group == "nor-littlefs":
        scratch = root / "demos" / b / "scratch"
        return scratch / "v2" / case if case == "nor_map" else scratch / case
    if group == "media":
        return root / "demos" / b / case
    if group in {"guard-core", "guard-io"}:
        return root / "next-regression" / key
    if case == "benchmark" or group in {"adc-f407", "nor-scratch", "display_demo", "storage_demo"}:
        return stage / "refit" / key
    if key in ("h743zi-latency", "h743zi-compact"):
        return root / "next-cycles" / key
    return stage / "coverage" / key


def inspect(project, *, verify=False):
    """Re-derive file identities from an existing build. Redact paths from public results."""
    out = project / ".ss/build"
    if verify:
        baseline.command(project, "verify")
    ev = replay.read(out / "evidence.json")
    for file in ("commands.json", "image.json", "firmware.elf", "firmware.hex", "firmware.bin",
                 "report.json", "toolchain.json"):
        require(digest(out / file) == ev["files"][file], "altered build input " + file)
    baseline.file_map(project.resolve(), ev["inputs"]["project"], "project")
    image = replay.read(out / "image.json")
    summary = replay.read(out / "report.json")
    name, mode = summary["project"], image["mode"]
    tools = replay.read(out / "toolchain.json")
    lean = summary["lean"]
    require(not ev["simulation"] and not image["simulation"] and image["outcome"] == "IMAGE_CONSISTENT"
            and image == summary["image"] and summary["status"] == mode.upper()
            and mode in ("Standard", "Protected") and summary["toolchain"] == tools
            and ev["toolchain"] == ev["files"]["toolchain.json"], "invalid firmware evidence")
    if mode == "Protected":
        require(tools["policy"] == "protected-v1" and lean["theorems"] > 0
                and lean["status"] == "MODEL_AND_NUMERIC_CHECKS_PASSED", "missing configured checks")
    src = dict(inputs=identity(ev["inputs"]), commands=ev["command_digest"],
               toolchain=ev["toolchain"], kernel=ev["kernel"])
    sizes = dict(flash=image["flash"]["programmed_bytes"], ram=image["ram"]["loaded_or_reserved"],
                 timer=image["time_enforcement"], cache=image["cache"])
    row = dict(config=image["configuration_sha256"], mode=mode, elf=image["elf_sha256"],
               source=src, image=sizes, project=ev["inputs"]["project"])
    route = relocate.command_row(project, ROOT, row)
    files = {ext: ev["files"]["firmware." + ext] for ext in ("hex", "bin")}
    require(all(image[ext + "_sha256"] == value for ext, value in files.items()), "image digest mismatch")
    extra = dict(**files, rates=image["clock_tree"], route=route,
                 theorems=lean["theorems"] if lean else None, name=name)
    public = dict(versions=tools["tools"], policy=tools["policy"], cpu=tools.get("cpu"),
                  abi=tools.get("gcc_abi"), profile=tools.get("profile_sha256"),
                  direct_rustc=tools.get("direct_rustc"), link=tools.get("link_policy"),
                  libraries_policy=tools.get("runtime_library_identity"),
                  cargo_config=bool(tools.get("project_cargo_configs")),
                  extensions=tools.get("third_party_firmware_extensions"),
                  environment_override=bool(tools["environment_keys"]),
                  libraries={k: v["sha256"] for k, v in tools.get("runtime_libraries", {}).items()})
    return row, extra, public, ev["inputs"]["sdk"]


def same_receipt(key, row, extra, test):
    p, s = test["program"], test["source"]
    b = key.split("-", 1)[0]
    name = "benchmark" if key.endswith("-benchmark") else test["observation"]["test"]
    require(p["model"] == replay.prepare.BOARDS[b][0] and baseline.applies(row, test)
            and row["project"] == s["project"] and s["kernel"] == row["source"]["kernel"]
            and p["lean_theorems"] == extra["theorems"] and extra["name"] == name
            and all(extra[ext] == test[ext] for ext in ("bin", "hex", "rates"))
            and {n: extra["route"][n] for n in ROUTE} == s["normalized"],
            "different configuration, project, commands, image or toolchain " + key)


def base_keys():
    return set(replay.read(baseline.DEFAULT)["runs"])


def local_receipts(stage, missing):
    """Only read existing observations. No probe or file writes."""
    active = {}
    for key in sorted(missing):
        folder = stage.parent / "live" / key
        if not (folder / "observation.json").is_file():
            continue
        d = directory(stage, key, "")
        row = physical.collect(d, folder)
        live_check(key, row)
        active[key] = row
    return active


def live_check(key, sample):
    # replay.verify applies the original 104-case acceptance logic including
    # the SSD1, DMA, SSBT1, control-loop and service-specific decoders.
    legacy = dict(sample, source={field: sample["source"][field] for field in SRC_FIELDS})
    replay.verify("current", key, legacy)
    end = 0x08000000
    for start, size in sample["program"]["segments"]:
        begin = int(start, 16)
        require(end <= begin < begin + size <= 0x08020000, "outside authorized region")
        end = begin + size
    require(sample["schema"] == physical.SCHEMA and sample["observation"]["matched_elf"]
            and sample["observation"]["result"] == "PASS", "missing physical result")


def collect(stage, revision):
    blocks = label_rows()
    out = dict(schema=baseline.SCHEMA, revision=revision, runs={}, extra={}, tools={})
    for key in sorted(base_keys() | set(blocks)):
        group = blocks.get(key, ("", None))[0]
        d = directory(stage, key, group)
        row, extra, toolchain, sdk = inspect(d)
        if key in blocks:
            same_receipt(key, row, extra, blocks[key][1])
        require(out.setdefault("sdk", sdk) == sdk, "mixed SDK build " + key)
        require(out["tools"].setdefault(row["source"]["toolchain"], toolchain) == toolchain,
                "conflicting tools")
        out["runs"][key], out["extra"][key] = row, extra
    return out, local_receipts(stage, base_keys() - blocks.keys())


def verify_compatibility(row, route, previous, old_route):
    """Legacy observations lack HEX/BIN digests. Reuse only for the exact final ELF."""
    return (all(row[f] == previous[f] for f in ("mode", "config", "elf", "project", "image"))
            and all(row["source"][f] == previous["source"][f] for f in ("toolchain", "kernel"))
            and all(route[f] == old_route[f] for f in ROUTE))


def verify_extra(row, extra):
    route = extra["route"]
    require(route["row"] == identity(row) and route["raw"] == row["source"]["commands"]
            and route["substitutions"] > 0 and route["rows"] > 0
            and all(map(replay.digest, [extra["bin"], extra["hex"], route["canonical"], row["elf"],
                                        row["config"], *row["source"].values()])),
            "invalid artifact identities or command record")
    require(row["mode"] in ("Protected", "Standard") and (row["mode"] != "Protected"
            or type(extra["theorems"]) is int and extra["theorems"] > 0),
            "missing configuration theorem count")


def check(builds, live, *, blocks=None):
    blocks = label_rows() if blocks is None else blocks
    records = baseline.reference()
    keys = set(baseline.keys(records))
    earlier = replay.read(baseline.DEFAULT)
    original_routes = replay.read(relocate.ROUTES)
    relocate.check_index(earlier, original_routes)
    require(set(builds["runs"]) == set(builds["extra"]) == set(blocks) | keys
            and live.keys() <= keys - blocks.keys(), "missing, extra or duplicate board profile")
    require(set(builds["tools"]) == {r["source"]["toolchain"] for r in builds["runs"].values()},
            "incomplete toolchain index")
    view = {**builds, "runs": {k: builds["runs"][k] for k in keys}}
    import revision
    if identity(view["sdk"]) == revision.CURRENT:
        # Check both original immutable indices. The second is the Alpha
        # campaign before the SD PIO and CAN clock fixes. Its manifest is
        # pinned and the current descendants must still match on disk.
        import alpha_delta as delta
        require(view["sdk"] == revision.device_sdk(), "unrecognized archive inputs")
        reference = delta.refresh.reference()
        require(identity(reference) == delta.REFERENCE and view["revision"] == reference["revision"]
                and view["runs"] == {k: reference["runs"][k] for k in keys},
                "modified archived board input")
        archived, _ = delta.load()
        require(archived["sdk"] == delta.lineage.campaign(), "changed Alpha replay inputs")
        baseline.check_records(dict(archived, runs={k: archived["runs"][k] for k in keys}), records)
        prior = baseline.classify(view, records)
    else:
        prior = baseline.check(view, records)
    result = {}
    for k, row in builds["runs"].items():
        extra = builds["extra"][k]
        verify_extra(row, extra)
        tools = builds["tools"][row["source"]["toolchain"]]
        require(tools["policy"] == ("protected-v1" if row["mode"] == "Protected" else "standard")
                and tools["versions"]["rustc"] and tools["versions"]["gcc"], "bad build identity")
        if row["mode"] == "Protected":
            import demos_live
            demos_live.check_platform(k.split("-")[0], {**tools, "tools": tools["versions"]})
            require(tools["direct_rustc"] is True and tools["extensions"] is False
                    and tools["libraries_policy"] == "pinned digests" and not tools["cargo_config"]
                    and not tools["environment_override"] and tools["link"] ==
                    "explicit script, no relaxation, section GC and no build id", "different Protected policy")
        require(identity({"sdk": builds["sdk"], "project": row["project"]}) == row["source"]["inputs"],
                "changed SDK or fixture inputs " + k)
        old, old_label = prior.get(k, (None, None))
        if k in live:
            live_check(k, live[k])
            same_receipt(k, row, extra, live[k])
            result[k] = ("PASS", "board-changes")
        elif k in blocks:
            label, sample = blocks[k]
            if k in keys:
                live_check(k, sample)
            same_receipt(k, row, extra, sample)
            result[k] = ("PASS", label)
        elif old in ("same_inputs", "same_artifact") and verify_compatibility(
                row, extra["route"], earlier["runs"][k], original_routes["runs"][k]):
            result[k] = ("PASS", "R1/" + old_label)
        else:
            result[k] = ("UNKNOWN", "无同制品实测")
        if old == "FAIL":
            result[k] = ("FAIL", "R1/" + old_label)
    return result


def check_project(builds, key, folder):
    row, extra, tools, sdk = inspect(folder.resolve(strict=True), verify=True)
    a, b = builds["runs"][key], builds["extra"][key]
    require(builds["tools"][a["source"]["toolchain"]] == tools and sdk == builds["sdk"],
            "different SDK or tools")
    require({k: v for k, v in b.items() if k != "route"} == {k: v for k, v in extra.items() if k != "route"},
            "different final image or clock")
    print(key, relocate.compare(key, a, row, b["route"], extra["route"]))


def negative(builds, live):
    """Reject changes to inputs, order, mode, program bytes, and observation state."""
    key = "f407ve-dma"
    good, extra = builds["runs"][key], builds["extra"][key]
    cases = 0
    for field in ("bin", "hex", "rates", "theorems", "name", "route"):
        bad = deepcopy(extra)
        if field == "route":
            bad[field]["canonical"] = "0" * 64
        else:
            bad[field] = "changed"
        try:
            same_receipt(key, good, bad, live[key])
        except ValueError:
            cases += 1
    for field in ("config", "mode", "elf", "project", "source"):
        bad = deepcopy(good)
        if field == "source":
            bad[field]["toolchain"] = "0" * 64
        else:
            bad[field] = "changed"
        try:
            same_receipt(key, bad, extra, live[key])
        except ValueError:
            cases += 1
    for change in ("matched_elf", "timeout_then_completion"):
        sample = deepcopy(live[key])
        sample["observation"][change] = False
        try:
            live_check(key, sample)
        except ValueError:
            cases += 1
    require(cases == 13, "incorrectly accepted a changed image or receipt")
    print("PASS", cases, "rejection controls")


def label(key, result):
    status, name = result
    if name.startswith("R1/"):
        path = "checkpoints/" + name.split("/")[1]
    elif status == "PASS":
        path = "validation/" + name
    else:
        return status + " " + name
    return f"[{status} {name}](../../tests/acceptance/{path}.json)"


def render(builds, current):
    prior = replay.read(baseline.DEFAULT)
    keys = set(prior["runs"])
    old_route = replay.read(relocate.ROUTES)["runs"]
    matched = {k for k in keys if verify_compatibility(builds["runs"][k], builds["extra"][k]["route"],
                                                       prior["runs"][k], old_route[k])}
    counts = Counter(current[k][0] for k in keys)
    reused = sum(current[k][1].startswith("R1/") and current[k][0] == "PASS" for k in keys)
    rows = [
        "# 三板制品与实测对应表",
        "",
        "[当前验收](MATRIX.md) · [资源与测量](MEASUREMENTS.md) · [保护与恢复](PROTECTED_RUNS.md) · "
        "[原始输入](../../tests/acceptance/validation/reference-builds.json) · [当前制品差异](../../tests/acceptance/validation/device-builds.json)",
        "",
        f"本轮核查 {len(builds['runs'])} 个不同构建配置。SDK 输入基线 `{builds['revision'][:12]}`，"
        f"原 104 项台架清单 `{prior['revision'][:12]}`。"
        f"两版中 {len(matched)} 项的工程输入、工具、归一化命令、配置、资源、内核摘要及 ELF 一致。"
        f"原工况中 {counts['PASS']-reused} 项采用本轮上板记录，{reused} 项按相同制品复用，"
        f"FAIL {counts['FAIL']} 项，UNKNOWN {counts['UNKNOWN']} 项。",
        "",
        "控制器修复后，对原制品表和另两份 H743 缓存配置共 139 项进行重建。"
        "125 项的 ELF、BIN、HEX、资源和规范化命令未变。12 项含独占内部定时器，"
        "另有两项 F407 分步通信的 BIN 仅改变了 `driver.rs` 源位置行号 253→249。"
        "14 项均[重新烧录并核对](../../tests/acceptance/validation/device-reruns.json)。"
        "三份新增[故障恢复镜像](DEVICE_RECOVERY.md)另列，未计入原表。"
        "以 `python tests/acceptance/revision.py --check --negative` 核对基线、SDK 差异、制品变化及重测。"
        "[观测异常和恢复到 Standard 的记录](../../tests/acceptance/validation/device-observations.json)单独留存。",
        "",
        "每个单元的前两列为编程 Flash 和加载或预留 RAM 字节，括号为相对原构建的增量。"
        "受测对象是表中列出的具体镜像。同一份应用换系统配置、编译器、时钟或内存布局均需重新分析。"
        "首列名称包含板卡代号和实际台架用例。链接指向采样文件，完整 SHA-256、工具与命令归一化摘要在上方清单中。",
        "",
        "原观察没有 HEX/BIN 摘要，复用限于相同 ELF 已验证加载内容。"
        "对于本轮早期制品，当前 SDK 重新生成后还核对 HEX、BIN、时钟计划、Lean 配置计数与编译命令。"
        "不同阶段的 SDK 输入摘要保留原值。相同制品可复用对应的运行观察，不能据此复用其他源码审查或证明。",
        "",
        "## 原 104 项",
    ]
    for is_old in (True, False):
        if not is_old:
            rows += ["", "## 其他配置、示例及外设", ""]
        rows += ["", "| 板与工况 | 模式 | Flash B | RAM B | ELF 前缀 | 观察 |",
                 "| --- | --- | ---: | ---: | --- | --- |"]
        for k in sorted(builds["runs"], key=lambda s: (s.split("-", 1)[-1], s)):
            if (k in keys) != is_old:
                continue
            r = builds["runs"][k]
            sizes = []
            for item in ("flash", "ram"):
                number = r["image"][item]
                sizes.append(str(number) + (f" ({number - prior['runs'][k]['image'][item]:+d})" if is_old else ""))
            rows.append(f"| {k} | {r['mode']} | {sizes[0]} | {sizes[1]} | `{r['elf'][:12]}` "
                        f"| {label(k, current[k])} |")
    rows += ["", "## 复核和适用条件", "",
             "`python tests/acceptance/board_delta.py --check --negative` 只运行离线核对。"
             "另可用 `--project 工况名 工程目录` 在本地验证选定工程再比较。"
             "工程中的 .ss/build 必须来自当前 SDK。"
             "只有项目根、SDK 根允许规范化，文件、工具、参数、顺序、镜像、计费配置和工具运行库都需保留。",
             "",
             "F407 与 G474 的 PLL 定时器初始镜像因 `arch/arm/driver.rs` 的源位置行号 110→112 各变化一个字节，"
             "当时换成[重烧记录](../../tests/acceptance/validation/clock-current.json)。"
             "[较早的 M4 记录](../../tests/acceptance/validation/clock-m4.json)原样保留。两者均由本轮控制器改动后的再次实测接替。"
             "物理观察限于各自的采样时段，计数回退、无效读数、外部链路、断电持久性和测量上界另行评价。"]
    return "\n".join(rows) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path, metavar="STAGE", help="use existing verified local builds")
    parser.add_argument("--revision", help="SDK Git commit for --collect")
    parser.add_argument("--write", action="store_true", help="regenerate the Markdown table")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--negative", action="store_true")
    parser.add_argument("--project", nargs=2, metavar=("KEY", "FOLDER"))
    args = parser.parse_args()
    blocks = None
    if args.collect:
        if not args.revision or not re.fullmatch("[a-f0-9]{40}", args.revision):
            parser.error("provide the full SDK revision")
        require(not BUILDS.exists() and not CURRENT.exists(), "will not replace archived evidence")
        builds, live = collect(args.collect.resolve(strict=True), args.revision)
    else:
        import revision
        builds, live, blocks = revision.board_inputs()
    result = check(builds, live, blocks=blocks)
    text = render(builds, result)
    if args.negative:
        negative(builds, live)
    if args.project:
        key, path = args.project
        check_project(builds, key, Path(path))
    if args.collect:
        for path, obj in ((BUILDS, builds), (CURRENT, live)):
            with path.open("x", encoding="utf8", newline="\n") as f:
                json.dump(obj, f, sort_keys=True, separators=(",", ":"))
                f.write("\n")
    if args.write:
        TABLE.write_text(text, "utf8", newline="\n")
    if args.check:
        require(TABLE.read_text("utf8") == text, "stale board delta report")
    print("PASS evidence consistency", len(result), "recorded", dict(Counter(v[0] for v in result.values())))


if __name__ == "__main__":
    main()
