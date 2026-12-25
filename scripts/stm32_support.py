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
            "archived_builds":checks,"historical_boot":boards,"parts":parts}


def render(table):
    t=table["totals"]
    mx=table["input_index"]
    lines=["# STM32 料号与构建记录","",
           "选择完整料号，使用 `ss assess --mcu <料号> --json` 预检，再用 `ss assess board.ioc --json` 或 `ss assess . --json` 核对具体工程。使用当前的编译器重新构建并运行 `ss verify .` 后，才有当前工程的制品结论。",
           "",
           "## 四级支持口径（严格区分，互不混同）",
           "",
           "| 层级 | 数量与范围 | 实际能力边界 | 明确不宣称的内容 |",
           "|---|---:|---|---|",
           f"| 原生已审阅型号（Tier A） | {t['parts']} 个订货号 | 内置原生 Rust 外设数据库、引脚复用/DMA/时钟树求解；{t['standard_starter']} 个支持 Standard minimal，{t['protected_adapter']} 个具备 Protected 适配条件（{t['protected_starter']} 个支持 Protected 起步模板）；历史 ARM 构建覆盖 {t['standard_image']} 个 Standard、{t['protected_image']} 个 Protected | 不等于全型号实板验证；新增驱动与新修订均需按工程重新构建和实板验证 |",
           f"| 可解析 CubeMX Cortex-M 型号（Tier B） | 2,442 个 Cortex-M MCU（23 个系列） | 基于本机 CubeMX {mx['version']}（{mx['count']:,} 项目录，显式拒绝 232 颗 Cortex-A `STM32MP1/MP2`）生成项目内自包含 `[target]` 配置；提供 flat Standard 复位时钟启动 + 本地 STM32Cube HAL/LL 直接扩展及 Mixed Rust+C 工作流 | 无内置原生外设数据库；**拒绝 Protected（SS407）**；不分发 ST 数据库或固件包；元数据解析不等于全型号编译或实测支持 |",
           "| 代表性跨系列离线验证构建 | 25 个跨系列构建 + 7 组实包 HAL/LL 构建 | [cubemx_universal.py](../tests/engineering/cubemx_universal.py) 覆盖全部 23 个 Cortex-M 系列（M0/M0+/M3/M4/M7-SP/M7-DP/M33/M55）真实 ARM 交叉编译与 `ss verify`；[vendor_cubemx_hal_ll.py](../tests/engineering/vendor_cubemx_hal_ll.py) 使用本机 ST Cube 包验证 HAL/LL、纯 LL 与 Mixed Rust+C 构建及越权符号拒绝 | 仅证明静态配置与离线 ELF 一致性，不代表 2,442 个型号均已完成编译或硬件验证 |",
           f"| 历史真实硬件验证型号 | {t['boards']} 个参考板型号 | 仅 `STM32F407VET6`、`STM32G474RET6`（原记录按 `STM32G474RCT6` 限容构建）、`STM32H743ZIT6` 留存历史烧录、读回与台架观察记录，严格绑定原始固件与修订 | 不迁移至当前新增驱动、新封装或 Tier B 型号；本轮新增料号实板结论均为 `UNKNOWN` / `NOT RUN` |",
           "",
           f"- 本机 CubeMX {mx['version']} 的[目录抽样](../tests/engineering/port-inventory.json)有 {mx['count']:,} 个产品引用和 {mx['packages']:,} 个 XML 分组。只计目录识别。厂商数据库不随软件分发。",
           f"- SDK 内置 {t['parts']} 个已审阅 Tier A 原生 STM32 料号，{t['standard_starter']} 个可选 Standard minimal。{t['protected_adapter']} 个具备 Protected 适配条件，{t['protected_starter']} 个可用当前通用或小容量 Protected 起步模板。模板预检不保证任意应用链接成功。",
           f"- [按料号明细](stm32-support.json)记录 {t['standard_image']} 个 Standard 和 {t['protected_image']} 个 Protected 料号的既有 ARM 构建。每格定位到一个实际制品记录，跨修订计数。新增代码、其他封装和项目均不继承这些制品结论。",
           f"- {t['templates']} 个示例中，{t['portable']} 个模板提供 {t['pairs']:,} 个可选的料号组合。其余示例保留固定接线或仿真条件。详见[驱动与 IOC](STM32_DRIVERS.md) 与 [HAL/LL 分层](STM32_VENDOR.md)。",
           "",
           "| 子系列 | 料号 | Standard 构建 | Protected 适配 | Protected 起步 | Protected 构建 |",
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
        lines+=["以下料号的 32 KiB Flash 放不下当前 O0 的 Protected 起步模板。保留 Standard 和独立项目的实际链接检查。参见[容量不足记录](../tests/engineering/g4-ccm.json)。",
                "","、".join(short)+"。",""]
    lines+=["| 历史实物 | 当时的构建配置 | 可核实的最小范围 |","|---|---|---|"]
    for b in table["historical_boot"]:
        lines.append(f"| {b['board']} | {b['build']} | [启动与进展](../{b['source']}) |")
    lines+=["","G474 的工程按 RC 限制容量，后来确认实物是 RE。沿用[历史说明](KNOWN_ISSUES.md)和[四板复核](acceptance/FIELD_REVIEW.md)。同型号多个实物只计一个料号。本轮不增加实物通过数。","",
            "## 证据复核","",
            "JSON 中的 `standard_image` 和 `protected_image` 为文件名及结果键。打开 `tests/engineering/<文件名>.json` 的 `results[结果键]` 可查配置摘要、ELF、BIN、Flash、RAM 和证明计数。文件摘要在 `archived_builds`，缺少有效制品记录时保留 null。Protected 记录只计有配置证明的制品。证明计数不代表机器码已形式化证明。",
            "",
            "`instances` 为可能的控制器与系统资源清单。共享时钟、复用、预算占用、后端、DMA、权限和应用配置仍会收窄可用范围。RAM 为平台主链接区口径。表中实物仅引用当时的启动和进展，不保证新驱动、时限或产品符合性。",
            "",
            "构建主机工具后，执行 `python scripts/stm32_support.py --check` 复核。更新 SDK 时先检查输入证据和差异，再以 `--write` 重建两份文件。",""]
    return "\n".join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--cli",type=Path,default=ROOT/"target/debug/ss")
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
