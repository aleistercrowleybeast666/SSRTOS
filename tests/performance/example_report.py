"""Check today's template index and replay two frozen, pre-R1 evidence sets offline."""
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
# Pinned to the commits publishing these files. These hashes identify the
# archived rows only and make no claim about a current build.
ARCHIVE_SHA = "5088a0752ac691d0da4e0c2cac6923b7049c1afbf04d211fb6436f3ee17c324b"
RECHECK_SHA = "10ff1059048f6557e4ea5d5872904e0eb764c6bc8f7b8fbba46c489f74300ba6"
NEEDS_DEVICE = {"f103_adc", "sd_read", "sd_fat"}
# [self_test] from c29f7e7's system.toml files, unchanged for 9dd7a50's six.
# A template outside these sets expected zero faults. The archived JSON
# contains size and identity, not a transcript of those self-tests.
NO_SELF_TEST = {"amp", "driver", "esp32c3", "esp32s3", "f103", "f103_adc", "g474", "h743",
                "incremental", "minimal", "minimal_led", "sd_fat", "sd_read", "shell"}
EXPECTED_FAULTS = {"comprehensive": 1, "protected_access": 1, "protected_device": 1,
                   "protected_memory": 4, "protected_recovery": 3}
EXPERIMENTAL = {"esp32c3", "esp32s3", "amp"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_index():
    index = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    projects = {p.parent for name in ("system.toml", "hardware.toml") for p in EXAMPLES.glob("*/" + name)}
    linked = set(re.findall(r"\]\(([A-Za-z0-9_-]+)(?:/README\.md)?\)", index))
    names = {path.name for path in projects}
    require(names and names == linked, "template index mismatch " + str(sorted(names ^ linked)))
    for path in sorted(projects):
        name = path.name
        link = re.search(r"\]\((" + re.escape(name) + r"(?:/README.md)?)\)", index)
        require(link and (EXAMPLES / link.group(1)).exists(), "missing template link " + name)
        cfg = tomllib.loads((path / "system.toml").read_text(encoding="utf-8"))
        mcu = tomllib.loads((path / "hardware.toml").read_text(encoding="utf-8"))["mcu"]
        require(cfg["mode"] in ("Standard", "Protected") and isinstance(mcu, str) and mcu,
                "invalid current template " + name)
    return names


def archived(path, expected):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected, "changed historical evidence " + str(path))
    return json.loads(data)


def match_local(folder, row, expected_faults):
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
    if sim and expected_faults is not None:
        require(f'RESULT 0 FAULTS {expected_faults}' in report["simulation_log"], str(folder))


def rechecked(rows, matrix):
    changed = {(r["example"],r["output"]):r for r in rows}
    expected = {(name,kind) for name in SCOPE for kind in ("build","simulation")}
    require(len(changed) == len(rows) and set(changed) == expected and expected <= matrix.keys(),
            "missing, duplicate or unrelated recheck")
    for key, row in changed.items():
        require(all(row[k] == matrix[key][k] for k in ("target","mode","status","consistency","hardware_verified")),
                f"cannot apply the same profile to {key}")
    return changed


def render(local, subset_local=False):
    rows = archived(ARCHIVE, ARCHIVE_SHA)
    matrix = {(r["example"], r["output"]): r for r in rows}
    examples = {row["example"]: row for row in rows}
    require(len(matrix) == len(rows), "duplicate example image")
    newer = rechecked(archived(RECHECK, RECHECK_SHA), matrix)
    matrix.update(newer)
    builds = sims = checks = 0
    table = []
    for name, original in sorted(examples.items()):
        path = EXAMPLES / name
        mode, mcu = original["mode"], original["target"]
        expected_faults = None if name in NO_SELF_TEST else EXPECTED_FAULTS.get(name, 0)
        dev = mode == "Protected"
        profile, status = ("Protected 开发", "PROTECTED_DEV_UNVERIFIED") if dev else ("Standard", "STANDARD")
        if name in EXPERIMENTAL:
            profile, status = "Standard 实验", "STANDARD_EXPERIMENTAL"
        sizes, summary = "—|—", "需实物"
        for output in ("protected-dev" if dev else "build", "simulation"):
            sim = output == "simulation"
            if (sim and name in NEEDS_DEVICE) or (not sim and name == "amp"):
                continue
            row = matrix.pop((name, output))
            require(row["target"] == mcu and row["mode"] == mode and row["status"] == status
                    and row["consistency"] == "IMAGE_CONSISTENT" and row["hardware_verified"] is False
                    and all(type(row[k]) is int and row[k] > 0 for k in ("ram_reserved", "flash_programmed"))
                    and all(re.fullmatch("[a-f0-9]{64}", row[k]) for k in ("elf_sha256", "bin_sha256"))
                    and (not dev or (row["theorems"] or 0) > 0), f"{name} {output}")
            if local or (subset_local and (name, output) in newer):
                match_local(path / ".ss" / output, row, expected_faults)
            if sim:
                sims += 1
                if expected_faults is not None:
                    checks += 1
                    summary = f'预期 · {expected_faults} 异常'
                else:
                    summary = "平台仿真" if name in EXPERIMENTAL else "启动"
            else:
                builds += 1
                sizes = f'{row["flash_programmed"]:,}|{row["ram_reserved"]:,}'
        version = "9dd7a50" if name in SCOPE else "c29f7e7"
        table.append(f"|{name}|{version}|{profile}|{mcu}|{sizes}|{summary}|")
    require(not matrix, "unexpected historical example records")
    return f"""# 示例构建与仿真历史记录

[当前模板入口](../examples/README.md)给出使用说明与现行命令。下表固定在两次历史归档，不随新模板或当前配置变化。当前版本的构建、仿真、硬件状态须单独核查。

- `c29f7e7` 提交的[历史矩阵](../tests/performance/results/examples.json)包含 {len(examples)} 个工程和 {len(rows)} 份记录。`9dd7a50` 提交的[更新子集](../tests/assurance/results/examples.json)只替换下表标注的 {len(SCOPE)} 个工程，共 {len(newer)} 份记录。提交号定位归档，不能据此断言构建时源码版本。
- 合并后包含 {builds} 份目标镜像和 {sims} 份仿真镜像。Flash 按目标镜像实际编程字节计，RAM 包含预留区。各数字包含当时的应用开销。`amp` 只有双核仿真，三个实物模板没有仿真镜像。
- 仿真列按当时配置标明 {checks} 个自检的预期异常数。记录保存镜像摘要、目标和尺寸，无法离线重放当时的运行轨迹。
- 旧版 Protected 开发镜像使用 `--protected-dev` 和 `PROTECTED_DEV_UNVERIFIED`。该标记仅用于解读历史记录。当前由 `system.toml` 选择运行模式，使用 `ss build` 与 `ss verify`，制品复核和[台架记录](TEST_REPORT.md)分别报告。

|示例|归档提交|历史模式|当时目标|Flash B|RAM B|仿真条件|
|---|---|---|---|---:|---:|---|
{chr(10).join(table)}

## 复核

执行 `python tests/performance/example_report.py --check` 离线核对两批固定 JSON 的 SHA-256、记录结构与此表，同时单独检查当前模板索引、模式和目标。无需 Git、工具链或旧制品。仅在保存有旧版 `.ss` 目录时使用 `--subset-local` 比对第二批制品，或使用 `--local` 比对表中两批制品。不同工具链或目录构建的摘要可能不同。

重新构建全部示例可运行 `python tests/host/all_examples.py`，默认结果另存至 `target/acceptance/examples.json`。该操作需要各目标工具链且会重建示例的 `.ss` 目录。快速检查可只指定 `minimal control_loop services`。
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--subset-local", "--current-local", dest="subset_local", action="store_true",
                        help="match only the six legacy projects archived in 9dd7a50")
    args = parser.parse_args()
    current = check_index()
    text = render(args.local, args.subset_local)
    if args.check:
        require(text == DOC.read_text(encoding="utf-8"), "stale example report")
    else:
        DOC.write_text(text, encoding="utf-8", newline="\n")
    detail = ", local ELF/BIN and reports" if args.local else ", 12 local legacy images" if args.subset_local else ""
    print(f"PASS two historical example ledgers{detail}, {len(current)} current template index entries")
