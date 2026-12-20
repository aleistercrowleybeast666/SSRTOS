"""Summarize the shipped example matrix and optionally match the local build tree."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
ARCHIVE = ROOT / "tests/performance/results/examples.json"
DOC = ROOT / "docs/EXAMPLE_RESULTS.md"
RECHECK = ROOT / "tests/assurance/results/examples.json"
SCOPE = {"driver","shell","dynamic","rust_dynamic","ipc","telemetry"}
NEEDS_DEVICE = {"f103_adc", "sd_read", "sd_fat", "stepped_io"}
EXPERIMENTAL = {"esp32c3", "esp32s3", "amp"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def match_local(folder, row, test):
    report = json.loads((folder / "report.json").read_bytes())
    image = json.loads((folder / "image.json").read_bytes())
    sim = row["output"] == "simulation"
    require(image == report["image"] and report["simulation"] == image["simulation"] == sim
            and report["mcu"] == row["target"] and report["status"] == row["status"]
            and report["mode"] == row["mode"] and not report["hardware_verified"]
            and not report["verified_protected"] and not image["verified_protected"]
            and image["flash"]["programmed_bytes"] == row["flash_programmed"]
            and image["ram"]["loaded_or_reserved"] == row["ram_reserved"]
            and (report["lean"] or {}).get("theorems") == row["theorems"], str(folder))
    for ext in ("bin", "elf"):
        digest = hashlib.sha256((folder / f"firmware.{ext}").read_bytes()).hexdigest()
        require(row[f"{ext}_sha256"] == image[f"{ext}_sha256"] == digest, f"{folder} {ext}")
    if sim and test:
        require(f'RESULT 0 FAULTS {test["expected_faults"]}' in report["simulation_log"], str(folder))


def rechecked(rows, matrix):
    changed = {(r["example"],r["output"]):r for r in rows}
    expected = {(name,kind) for name in SCOPE for kind in ("build","simulation")}
    require(len(changed) == len(rows) and set(changed) == expected and expected <= matrix.keys(),
            "missing, duplicate or unrelated recheck")
    for key, row in changed.items():
        require(all(row[k] == matrix[key][k] for k in ("target","mode","status","consistency","hardware_verified")),
                f"cannot apply the same profile to {key}")
    return changed


def render(local, current_local=False):
    rows = json.loads(ARCHIVE.read_bytes())
    matrix = {(r["example"], r["output"]): r for r in rows}
    examples = sorted(path.parent for path in EXAMPLES.glob("*/system.toml"))
    require(len(matrix) == len(rows), "duplicate example image")
    newer = rechecked(json.loads(RECHECK.read_bytes()), matrix)
    matrix.update(newer)
    index = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    builds = sims = checks = 0
    table = []
    for path in examples:
        name = path.name
        require(re.search(r"\]\(" + re.escape(name) + r"(?:/README.md)?\)", index), "index missing " + name)
        cfg = tomllib.loads((path / "system.toml").read_text(encoding="utf-8"))
        mcu = tomllib.loads((path / "hardware.toml").read_text(encoding="utf-8"))["mcu"]
        test = cfg.get("self_test")
        dev = cfg["mode"] == "Protected"
        profile, status = ("Protected 开发", "PROTECTED_DEV_UNVERIFIED") if dev else ("Standard", "STANDARD")
        if name in EXPERIMENTAL:
            profile, status = "Standard 实验", "STANDARD_EXPERIMENTAL"
        sizes, summary = "—|—", "需实物"
        for output in ("protected-dev" if dev else "build", "simulation"):
            sim = output == "simulation"
            if (sim and name in NEEDS_DEVICE) or (not sim and name == "amp"):
                continue
            row = matrix.pop((name, output))
            require(row["target"] == mcu and row["mode"] == cfg["mode"] and row["status"] == status
                    and row["consistency"] == "IMAGE_CONSISTENT" and row["hardware_verified"] is False
                    and all(type(row[k]) is int and row[k] > 0 for k in ("ram_reserved", "flash_programmed"))
                    and all(re.fullmatch("[a-f0-9]{64}", row[k]) for k in ("elf_sha256", "bin_sha256"))
                    and (not dev or (row["theorems"] or 0) > 0), f"{name} {output}")
            if local or (current_local and (name, output) in newer):
                match_local(path / ".ss" / output, row, test)
            if sim:
                sims += 1
                if test:
                    checks += 1
                    summary = f'自检 · {test["expected_faults"]} 异常'
                else:
                    summary = "平台仿真" if name in EXPERIMENTAL else "启动"
            else:
                builds += 1
                sizes = f'{row["flash_programmed"]:,}|{row["ram_reserved"]:,}'
        link = name + ("/README.md" if (path / "README.md").is_file() else "")
        version = "本轮重建" if name in SCOPE else "历史"
        table.append(f"|[{name}](../examples/{link})|{version}|{profile}|{mcu}|{sizes}|{summary}|")
    require(not matrix, "unexpected example records")
    return f"""# 示例构建与仿真清单

[模板入口](../examples/README.md)共 {len(examples)} 个工程，已核对 {builds} 份目标镜像和 {sims} 份仿真镜像。后者有 {checks} 个带 `[self_test]` 的结束条件。[历史矩阵](../tests/performance/results/examples.json)保留原始 ELF 与 BIN 摘要。软件保证轮只重建下表标明的 {len(SCOPE)} 个工程，[新记录](../tests/assurance/results/examples.json)共 {len(newer)} 份镜像。其他记录只说明当时构建，不能视为新源码的测试结果。

驱动包现在要求 MPU、设备权限和分离链接。旧版平坦示例的资源占用不能用于估计新版。各示例包含应用资源，不能相加或用作内核上限。

- 两列字节数只列目标镜像，含应用和启动代码。Flash 按实际编程字节计，RAM 包含预留区。`amp` 只有双核仿真。
- 自检要求固件返回零且异常次数符合预期。启动仅检查程序开始执行和节拍推进。平台仿真按各实验端口的结束条件执行。需实物的三项检查了仿真拒绝码 `SS512`。
- Protected 开发镜像使用 `--protected-dev`，全部标记 `PROTECTED_DEV_UNVERIFIED`。本表没有硬件验收或正式验证结论。[台架记录](TEST_REPORT.md)使用实板配置，芯片、引脚和测量代码可能与模板不同。

|示例|证据|模式|模板目标|Flash B|RAM B|仿真|
|---|---|---|---|---:|---:|---|
{chr(10).join(table)}

## 复核

在工程根目录执行 `python tests/performance/example_report.py --check` 即可离线比对清单、示例配置和索引。附加 `--current-local` 核对本轮子集的本地制品。附加 `--local` 要求分别保留表中两批构建的全部 `.ss` 目录，逐一重算 ELF、BIN 摘要，核对报告和自检结果。不同工具链或目录构建的摘要可能不同。

重新构建全部示例可运行 `python tests/host/all_examples.py`，默认结果另存至 `target/acceptance/examples.json`。该操作需要各目标工具链且会重建示例的 `.ss` 目录。快速检查可只指定 `minimal control_loop services`。
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--current-local", action="store_true", help="match just the six rebuilt projects")
    args = parser.parse_args()
    text = render(args.local, args.current_local)
    if args.check:
        require(text == DOC.read_text(encoding="utf-8"), "stale example report")
    else:
        DOC.write_text(text, encoding="utf-8", newline="\n")
    detail = ", local ELF/BIN and reports" if args.local else ", 12 current local images" if args.current_local else ""
    print("PASS example matrix, separated legacy/current results, modes, targets and index" + detail)
