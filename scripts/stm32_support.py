"""Rebuild the public STM32 support table from the installed SDK and recorded results.

Deliberately keep package recognition, adapter eligibility, historical image
checks and older lab observation independent. A passing row never promotes a
new artifact or a whole controller family to hardware verified.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from collections import defaultdict

ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT/"tests/engineering"
SOURCES=("variants-9f-build","variants-9e-build","variants-9cd-build","variants-9b-build",
         "variants-build","variant-m0","variant-compact","variants-new-g4","variants-new-small",
         "budget-binding","g4-ccm")
BOARDS={"f407ve":"STM32F407VET6","g474rc":"STM32G474RET6","h743zi":"STM32H743ZIT6"}


def require(ok,message):
    if not ok:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(v):
    return isinstance(v,str) and re.fullmatch("[0-9a-f]{64}",v)


def valid(row):
    mode=row.get("mode")
    return (isinstance(row.get("mcu"),str) and re.fullmatch(r"STM32[A-Z0-9]+",row["mcu"])
            and row.get("artifact")=="PASS" and row.get("hardware")=="UNKNOWN"
            and mode in ("Standard","Protected")
            and (mode!="Protected" or type(row.get("theorem_count")) is int and row["theorem_count"]>0)
            and all(digest(row.get(key)) for key in ("elf","binary"))
            and all(digest(row.get("inputs",{}).get(key)) for key in ("hardware.toml","system.toml"))
            and all(type(row.get(key)) is int and row[key]>0 for key in ("flash","ram")))


def evidence():
    checks={}
    selected={}
    for source in SOURCES:
        path=LAB/(source+".json")
        raw=path.read_bytes()
        data=json.loads(raw)
        require(data["schema"]==1 and data["scope"]=="real ARM cross-build and replay only"
                and digest(data["verifier"]) and digest(data["cli"]),source+" scope or tool identity")
        checks[source]=sha(raw)
        for case,row in sorted(data["results"].items()):
            if row.get("artifact")=="FAIL" and row.get("expected_rejection") is True:
                continue
            require(valid(row),source+" has an incomplete or unclassified record "+case)
            selected.setdefault((row["mcu"],row["mode"]),[source,case])
    return checks,selected


def hardware():
    result=[]
    for slug,board in BOARDS.items():
        rel="tests/hardware/results/"+slug+"-boot.json"
        raw=(ROOT/rel).read_bytes()
        data=json.loads(raw)
        written=data["program"]
        seen=data["observation"]
        need=seen["model"]==written["model"]==("STM32G474RCT6" if slug=="g474rc" else board)
        require(need and data["hardware"] is True and written["verified"] is True and
                digest(seen["elf"]) and seen["elf"]==written["elf"] and
                seen["matched_elf"] is True and seen["result"]=="PASS",slug+" mismatched lab record")
        result.append({"board":board,"build":seen["model"],"source":rel,"sha256":sha(raw)})
    return result


def extension_records():
    return [json.loads((LAB / (name + ".json")).read_bytes())
            for name in ("cubemx-universal", "vendor-cubemx-hal-ll", "reset-profiles")]


def mode_index(db, native, counts, modes):
    """Preserve the last grade wildcard only, including packages after it."""
    classes = modes["classes"]
    require(set(classes)=={"unavailable","standard_only","protected_capable","protected_board_verified"}
            and modes["database"]==db["version"], "wrong starter catalog")
    parts = {}
    for key, members in classes.items():
        require(isinstance(members,list) and members==sorted(members),"unsorted mode catalog")
        for ref in members:
            require(isinstance(ref,str) and re.fullmatch("STM32[A-Z0-9]+x?[A-Z0-9]*",ref)
                    and ref not in parts, "invalid or repeated order reference")
            parts[ref] = key
    require(len(parts)==modes["count"]==db["count"]-counts["non_mcu"] and native<=parts.keys()
            and len(classes["unavailable"])==counts["below_minimum"]
            and not native.intersection(classes["unavailable"])
            and set(classes["protected_board_verified"])==set(BOARDS.values()),
            "mode totals, historical references or exclusions do not reconcile")
    return parts


def starter_class(parts, mcu):
    if mcu in parts:
        return parts[mcu]
    pos = 13 if mcu.startswith("STM32WBA") else 12
    ref = mcu[:pos]+"x"+mcu[pos+1:]
    require(ref in parts and len(mcu)>pos and mcu[pos].isdigit(), "unknown order reference")
    return parts[ref]


def extension_summary(db, native, modes, universal, vendor, startup):
    """Only include recorded catalog and build results from a matching test run."""
    for batch, script in [(universal, "cubemx_universal.py"), (vendor, "vendor_cubemx_hal_ll.py"),
                          (startup, "reset_profiles.py")]:
        require(batch["schema"] == 1 and batch["physical"] == "NOT RUN" and
                batch["db"] == {k: db[k] for k in ("version", "sha256", "count")} and
                batch["test"] == sha((LAB / script).read_bytes()) and
                all(digest(batch[k]) and batch[k] == universal[k] for k in ("cli", "verifier")),
                "incompatible CubeMX report, database or test revision")
    index = universal["catalog"]
    counts, groups = index["counts"], index["groups"]
    require(digest(index["digest"]) and set(counts)=={"native","standard_config","below_minimum","non_mcu"}
            and all(set(row) <= set(counts) and all(type(n) is int and n>0 for n in row.values())
                    for row in groups.values()), "invalid catalog groups")
    require(all(type(value) is int and value == sum(g.get(k, 0) for g in groups.values())
                for k, value in counts.items()) and sum(counts.values()) == db["count"]
            and counts["native"] == len(native), "catalog counts do not reconcile")
    families = {k for k,v in groups.items() if "non_mcu" not in v}
    require(all(k.startswith("STM32MP") and set(groups[k])=={"non_mcu"}
                for k in groups.keys()-families), "invalid MPU group")
    index_by_part = mode_index(db,native,counts,modes)
    rows = universal["results"]
    packs = vendor["results"]
    for row in [*rows, universal["ioc"], *packs, *startup["results"]]:
        mcu = row.get("mcu")
        family = row.get("family")
        require(isinstance(mcu, str) and re.fullmatch("STM32[A-Z0-9]+", mcu) and mcu not in native and
                family in families and mcu.startswith(family.rstrip("+")) and
                row["mode"]=="Standard" and row["status"]=="PASS" and
                all(digest(row.get(k)) for k in ("elf","binary","profile")) and
                all(type(row.get(k)) is int and row[k]>0 for k in ("flash","ram","ram_limit","irq","reset_hz"))
                and row["ram"]<=row["ram_limit"], "invalid generic Standard build record")
    require({r["family"] for r in rows}==families and len(rows)==len({r["mcu"] for r in rows}) and
            all(r.get("mode_only_rejected") is True and type(r.get("mutation_rejected")) is bool
                and r.get("protected_adapter") is (starter_class(index_by_part,r["mcu"])=="protected_capable")
                for r in rows), "missing family, repeated part or unverified mode boundary")
    # Separately built starters have different names and may embed a different
    # config digest. Compare the target identity, then check the inspected operand.
    by_part = {r["mcu"]:r for r in rows}
    expected = {"STM32H563ZIT6":(64_000_000,640), "STM32U375CET6":(12_000_000,256),
                "STM32H723ZGT6":(64_000_000,128)}
    require(startup.get("phase")=="fixed" and len(startup["results"])==len(expected)
            and {r["mcu"] for r in startup["results"]}==expected.keys() <= by_part.keys(),
            "missing startup profile check")
    for row in startup["results"]:
        mcu = row["mcu"]
        hz, kib = expected[mcu]
        require(row.get("verdict")=="PASS" and row.get("tick_hz")==1000 and
                row.get("reload")==row.get("expected_reload")==hz//1000-1 and
                row.get("expected_hz")==row["reset_hz"]==by_part[mcu]["reset_hz"]==hz and
                row["profile"]==by_part[mcu]["profile"] and
                row.get("expected_startup_ram")==row.get("startup_ram")==kib*1024 and
                row["ram"]<=kib*1024<=row["ram_limit"], "incorrect startup or tick evidence")
    require(packs and all(r.get("source")=="cubemx+cmsis" and digest(r.get("header"))
                          and digest(r.get("snapshot")) and r.get("controllers") and
                          set(r["controllers"].values()) <= {"HAL","LL"} for r in packs) and
            len({(r["mcu"],r["snapshot"]) for r in packs}) == len(packs), "invalid Cube driver records")
    return {**counts, "families":len(families), "all_mcu":db["count"]-counts["non_mcu"],
            "generic":counts["standard_config"]+counts["below_minimum"],
            "reset_protected":sum(ref not in native and k=="protected_capable" for ref,k in index_by_part.items()),
            "cross_protected_adapter":sum(r["protected_adapter"] for r in rows),
            "cross_builds":len(rows), "catalog_digest":index["digest"],
            "vendor_builds":len(packs), "vendor_parts":len({r["mcu"] for r in packs}),
            "startup_checks":len(startup["results"]),
            "mutation_checks":sum(r["mutation_rejected"] for r in rows),
            "ioc_part": universal["ioc"]["mcu"], "physical": "NOT RUN"}


def compile_table(catalog):
    db=json.loads((LAB/"port-inventory.json").read_bytes())["cubemx"]
    checks,images=evidence()
    profiles=sorted((p for p in catalog["profiles"] if p["mcu"].startswith("STM32")),key=lambda p:p["mcu"])
    names={p["mcu"] for p in profiles}
    require(len(names)==len(profiles) and names,"invalid installed part catalog")
    starts={t["id"]:set(t["starter_mcus"]) for t in catalog["templates"] if t["starter_mcus"]}
    supported=starts["minimal"]
    protected=starts["protected_app"]|starts["protected_small"]
    require(all(s<=names for s in starts.values()),"unmatched part")
    # Preserve the original inventory byte-for-byte. The reference receipts
    # bind its digest. Current capabilities and badges are checked separately.
    modes={k:catalog["stm32_modes"][k] for k in ("classes","database","count")}
    classes=modes["classes"]
    require((set(classes["protected_capable"])|set(classes["protected_board_verified"])) & names == protected,
            "wrong native Protected eligibility")
    parts=[]
    for p in profiles:
        name=p["mcu"]
        require(not p["simulation_only"] and not p["experimental"],name+" unsupported scope")
        capability=p["protected"] and p["mpu"] and p["budget_timer"] is not None
        require(not p["protected_small_overflow"] or capability and name not in protected,
                name+" contradictory capacity")
        require(not (name in protected and not capability),name+" invalid Protected starter")
        flags="starter" if name in protected else "flash" if p["protected_small_overflow"] else (
              "adapter" if capability else "unavailable")
        devices=catalog["devices"][name]
        parts.append({"mcu":name,"package":p["package"],"cpu":p["cpu"],"driver":p["driver"],
                      "flash":p["flash_bytes"]//1024,"ram":p["ram_bytes"]//1024,
                      "budget":p["budget_timer"],"starter":name in supported,"protected":flags,
                      "standard_image":images.get((name,"Standard")),
                      "protected_image":images.get((name,"Protected")),
                      "instances":sorted(devices)})
    boards=hardware()
    require(all(b["board"] in names and b["build"] in names for b in boards),"missing historic profile")
    totals={"parts":len(parts),"standard_starter":sum(p["starter"] for p in parts),
            "protected_adapter":sum(p["protected"]!="unavailable" for p in parts),
            "protected_starter":len(protected),"templates":len(catalog["templates"]),
            "portable":len(starts),"pairs":sum(len(s) for s in starts.values()),
            "standard_image":sum(p["standard_image"] is not None for p in parts),
            "protected_image":sum(p["protected_image"] is not None for p in parts),
            "boards":len(boards)}
    return {"schema":1,"version":catalog["version"],"totals":totals,
            "scope":"Static candidates and historical ARM evidence. No current board or application guarantee.",
            "input_index":{k:db[k] for k in ("version","count","packages","sha256")},
            "stm32_modes":modes,"cubemx_review":extension_summary(db,names,modes,*extension_records()),
            "archived_builds":checks,"historical_boot":boards,"parts":parts}


def render(table):
    t=table["totals"]
    mx=table["input_index"]
    x=table["cubemx_review"]
    c={k:len(v) for k,v in table["stm32_modes"]["classes"].items()}
    lines=["# STM32 料号与构建记录","",
           f"按[出厂起步模板](PROTECTED_PORTS.md)归类，无法搭载 {c['unavailable']}、仅 Standard {c['standard_only']}、Standard + Protected {c['protected_capable']+c['protected_board_verified']:,}。历史 Protected 实板记录涉及 {c['protected_board_verified']} 个型号，单独标注。用 `ss stm32 modes --filter G474 --json` 查看具体原因和历史镜像。","",
           "选择完整料号，使用 `ss assess --mcu <料号> --json` 预检，再用 `ss assess board.ioc --json` 或 `ss assess . --json` 核对具体工程。使用当前的编译器重新构建并运行 `ss verify .` 后，才有当前工程的制品结论。",
           "",
           "当前 Protected 起步镜像见[全系列构建表](STM32_STARTERS.md)和[按型号检索](STM32_MODES.html)。下列原生构建列保留历史批次，零表示当时未收录。两批可能覆盖相同料号，请勿相加。", "",
           "## 目录、配置、制品与实板",
           "",
           "| 层级 | 数量与范围 | 实际能力边界 | 明确不宣称的内容 |",
           "|---|---:|---|---|",
           f"| 原生已审阅型号（Tier A） | {t['parts']} 个订货号 | 内置原生 Rust 外设数据库、引脚复用/DMA/时钟树求解；{t['standard_starter']} 个支持 Standard minimal，{t['protected_adapter']} 个具备 Protected 适配条件（{t['protected_starter']} 个支持 Protected 起步模板）；历史 ARM 构建覆盖 {t['standard_image']} 个 Standard、{t['protected_image']} 个 Protected | 不等于全型号实板验证；新增驱动与新修订均需按工程重新构建和实板验证 |",
           f"| 通用目标（Tier B） | {x['generic']:,} 条原生目录以外的 Cortex-M 引用 | {x['standard_config']:,} 条通过 Standard minimal 静态配置检查，{x['below_minimum']} 条低于 4 KiB 下限 | 其中 {x['reset_protected']:,} 条支持复位时钟下的 Protected CPU、MPU 和预算定时器。无通用外设授权。HAL/LL 仅限 Standard 且需本地包 |",
           f"| 代表性离线构建 | {x['families']} 个系列的 {x['cross_builds']} 个目标，另有 {x['ioc_part']} IOC 工程 | [通用目标](../tests/engineering/cubemx-universal.json)构建与 ELF 核对，另有 [HAL/LL](../tests/engineering/vendor-cubemx-hal-ll.json) {x['vendor_parts']} 个料号的 {x['vendor_builds']} 组本地包工程 | 结果绑定所列目标和制品，未推断全型号可链接或实板通过 |",
           f"| 历史真实硬件验证型号 | {t['boards']} 个参考板型号 | 仅 `STM32F407VET6`、`STM32G474RET6`（原记录按 `STM32G474RCT6` 限容构建）、`STM32H743ZIT6` 留存历史烧录、读回与台架观察记录，严格绑定原始固件与修订 | 不迁移至当前新增驱动、新封装或 Tier B 型号；本轮新增料号实板结论均为 `UNKNOWN` / `NOT RUN` |",
           "",
           f"- CubeMX {mx['version']} [原始目录](../tests/engineering/port-inventory.json)共 {mx['count']:,} 条引用。按 Family 字段汇总，排除 {x['non_mcu']} 条 Cortex-A，余下 {x['all_mcu']:,} 条 Cortex-M 已包含 {x['native']} 条原生引用。厂商数据库和固件包不随 SDK 分发。",
           f"- [启动复核](../tests/engineering/reset-profiles.json)检查 {x['startup_checks']} 个最小工程的配置及启动代码中写入的 SysTick 重装值。[板级假设和迁移说明](STM32_CLOCKS.md#通用-standard-的复位时钟与内存)。",
           f"- [离线测试](../tests/engineering/cubemx_universal.py)逐条核对原生 IOC 身份或通用最小模板配置。对 {x['cross_builds']} 个交叉构建样本确认仅改模式字段均会被拒绝，其中 {x['cross_protected_adapter']} 个已有独立 Protected 适配， {x['mutation_checks']} 个还验证了更改配置摘要后的 ELF 会被拒绝。通用工程首次建项及适配限制见[交接复核](HANDOFF.md)。",
           f"- SDK 内置 {t['parts']} 个已审阅 Tier A 原生 STM32 料号，{t['standard_starter']} 个可选 Standard minimal。{t['protected_adapter']} 个具备 Protected 适配条件，{t['protected_starter']} 个可用当前通用或小容量 Protected 起步模板。模板预检不保证任意应用链接成功。",
           f"- [按料号明细](stm32-support.json)记录 {t['standard_image']} 个 Standard 和 {t['protected_image']} 个 Protected 料号的既有 ARM 构建。每格定位到一个实际制品记录，跨修订计数。新增代码、其他封装和项目均不继承这些制品结论。",
           f"- {t['templates']} 个示例中，{t['portable']} 个模板提供 {t['pairs']:,} 个可选的料号组合。其余示例保留固定接线或仿真条件。详见[驱动与 IOC](STM32_DRIVERS.md) 与 [HAL/LL 分层](STM32_VENDOR.md)。",
           "",
           "| 原生子系列 | 料号 | Standard 历史构建 | Protected 适配 | Protected 起步 | Protected 历史构建 |",
           "|---|---:|---:|---:|---:|---:|"]
    families=defaultdict(list)
    for row in table["parts"]:
        families[row["mcu"][5:9]].append(row)
    for family,rows in sorted(families.items()):
        counts=[len(rows),sum(bool(r["standard_image"]) for r in rows),
                sum(r["protected"]!="unavailable" for r in rows),
                sum(r["protected"]=="starter" for r in rows),sum(bool(r["protected_image"]) for r in rows)]
        lines.append("| "+family+" | "+" | ".join(map(str,counts))+" |")
    short=[r["mcu"] for r in table["parts"] if r["protected"]=="flash"]
    lines+=["","## 保护与实物范围",""]
    if short:
        lines+=["以下料号的 32 KiB Flash 放不下当前 O0 的 Protected 起步模板。保留 Standard 和独立项目的实际链接检查。参见 [G4 容量记录](../tests/engineering/g4-ccm.json)和[移植边界](PROTECTED_PORTS.md)。",
                "","、".join(short)+"。",""]
    lines+=["| 历史实物 | 当时的构建配置 | 可核实的最小范围 |","|---|---|---|"]
    for b in table["historical_boot"]:
        lines.append(f"| {b['board']} | {b['build']} | [启动与进展](../{b['source']}) |")
    lines+=["","表内 G474 历史工程按 RC 限制容量，后来确认实物是 RE。沿用[历史说明](KNOWN_ISSUES.md)和[四板复核](acceptance/FIELD_REVIEW.md)。同型号多个实物只计一个料号。另见 [F407 多站](../tests/alpha/PORT_NIGHT.md)和 [G474RE 无线应用](../tests/alpha/G474_APPLICATION.md)记录。","",
            "## 证据复核","",
            "JSON 中的 `standard_image` 和 `protected_image` 为文件名及结果键。打开 `tests/engineering/<文件名>.json` 的 `results[结果键]` 可查配置摘要、ELF、BIN、Flash、RAM 和证明计数。文件摘要在 `archived_builds`，缺少有效制品记录时保留 null。Protected 记录只计有配置证明的制品。证明计数不代表机器码已形式化证明。",
            "",
            "`instances` 为可能的控制器与系统资源清单。共享时钟、复用、预算占用、后端、DMA、权限和应用配置仍会收窄可用范围。RAM 为平台主链接区口径。表中实物仅引用当时的启动和进展，不保证新驱动、时限或产品符合性。",
            "",
            "构建主机工具后，执行 `python scripts/stm32_support.py --check` 复核。更新 SDK 时先检查输入证据和差异，再以 `--write` 重建两份文件。",""]
    return "\n".join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    default = ROOT/"dist/ss.exe" if (ROOT/"manifest.json").is_file() else ROOT/"target/debug/ss"
    parser.add_argument("--cli",type=Path,default=default)
    action=parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check",action="store_true")
    action.add_argument("--write",action="store_true")
    args=parser.parse_args()
    cli=args.cli.resolve()
    raw=subprocess.check_output([str(cli),"catalog","--json"],cwd=ROOT,timeout=90)
    data=json.loads(raw)
    require(data.get("ok"),"rebuild ss-cli first")
    table=compile_table(data["data"])
    outputs={"stm32-support.json":json.dumps(table,sort_keys=True,separators=(",",":"))+"\n",
             "STM32_SUPPORT.md":render(table)}
    for key,content in outputs.items():
        path=ROOT/"docs"/key
        if args.write:
            path.write_text(content,"utf8",newline="\n")
        require(path.read_text("utf8")==content,f"stale {key}")
    print("PASS",table["totals"])


if __name__=="__main__":
    main()
