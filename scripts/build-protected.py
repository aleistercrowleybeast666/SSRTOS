"""Create checked, probe-free Protected demo projects for the three P0 boards."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import tomllib
from zipfile import ZipFile

import release
from kit_layout import public_data, require

# Reuse the Standard pack's exact CLI, independent verifier and board descriptions.
common = runpy.run_path(str(Path(__file__).with_name("build-boards.py")))
ROOT, prepare = common["ROOT"], common["prepare"]
cli, invoke = common["cli"], common["invoke"]
NAME = f"SSRTOS-{release.VERSION}-protected-boards"
TEMPLATE = ROOT / "tests/acceptance/pipeline"
BASELINE = ROOT / "tests/acceptance/validation/firmware.json"
DEMO_DATA = BASELINE.with_name("pipeline.json")
EXPECTED = {"records": 1, "pipeline": 0}
PIPELINE = ("source.c", "observer.c", "filter.rs", "system.toml")


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def projects(board, work):
    records = prepare.prepare(board, "records", work)
    pipeline = work / (board + "-pipeline")
    pipeline.mkdir()
    shutil.copyfile(records / "hardware.toml", pipeline / "hardware.toml")
    for name in PIPELINE:
        shutil.copyfile(TEMPLATE / name, pipeline / name)
    return {"records": records, "pipeline": pipeline}


def contract(project, model, faults):
    hardware = tomllib.loads((project / "hardware.toml").read_text(encoding="utf-8"))
    cfg = tomllib.loads((project / "system.toml").read_text(encoding="utf-8"))
    require(hardware["mcu"] == model and hardware["board"] == "SWD-HSI"
            and hardware["flash_bytes"] == 131072 and not hardware.get("devices")
            and not hardware.get("pins") and cfg["mode"] == "Protected"
            and cfg["self_test"]["expected_faults"] == faults
            and cfg["build"] == dict(opt="0", lto=False, lean=True, impact=True)
            and all(cfg["kernel"][k] is True for k in ("mpu", "enforce_permissions", "recovery"))
            and not any(app.get("permissions") for app in cfg["apps"]), "unexpected demo contract")


def check(project, simulation, faults):
    profile = "simulation" if simulation else "build"
    result = cli("test" if simulation else "build", project)
    checked = cli("verify", project, *(["--simulation"] if simulation else []))
    independent = invoke("ss-verify", project, profile)
    folder = project / ".ss" / profile
    image = json.loads((folder / "image.json").read_bytes())
    evidence = json.loads((folder / "evidence.json").read_bytes())
    require(image == independent and image["outcome"] == checked["image"] == result["image"]
            == "IMAGE_CONSISTENT" and checked["status"] == result["status"] == "PROTECTED"
            and checked["verification"]["status"] == "PASS"
            and checked["verification"]["scope"] == "artifact"
            and checked["lean_theorems"] == result["lean_theorems"] > 0
            and image["mode"] == result["mode"] == "Protected"
            and checked["simulation"] == image["simulation"] == evidence["simulation"] == simulation
            and all(image[k] == checked[k] for k in ("bin_sha256", "elf_sha256")),
            f"{project.name} {profile} verification failed")
    common["check_flash"](folder, image["flash"])
    for suffix in ("elf", "bin", "hex"):
        require(sha256((folder / ("firmware." + suffix)).read_bytes()).hexdigest()
                == image[suffix + "_sha256"], f"{project.name} {suffix} digest changed")
    if simulation:
        finish = f"RESULT 0 FAULTS {faults}"
        require(result["simulation"].splitlines()[-1] == finish, "unexpected QEMU result")
        return dict(qemu=finish, simulation_elf=image["elf_sha256"],
                    simulation_theorems=result["lean_theorems"])
    require(image["flash"]["base"] == 0x08000000
            and result["flash_programmed"] == image["flash"]["programmed_bytes"]
            and result["ram_reserved"] == image["ram"]["loaded_or_reserved"], "inconsistent layout")
    return dict(elf=image["elf_sha256"], config=image["configuration_sha256"],
                project=evidence["inputs"]["project"], flash=result["flash_programmed"],
                ram=result["ram_reserved"], theorems=result["lean_theorems"])


def reference_data():
    # Attach the independent demonstration by name. Never change the 104 original entries on disk.
    baseline = json.loads(BASELINE.read_bytes())
    demo = json.loads(DEMO_DATA.read_bytes())
    require(demo["schema"] == "ssrtos-pipeline-checkpoints-v1" and demo["board_inputs"] == baseline["revision"]
            and set(demo["boards"]) == set(common["BOARDS"]), "unrelated demo records")
    baseline["demo_revision"] = demo["build_revision"]
    for board, record in demo["boards"].items():
        ref = board + "-pipeline"
        require(ref not in baseline["runs"] and record["board"] == board, "wrong demo identity")
        baseline["runs"][ref] = record["image"]
    return baseline


def collect(board, case, project, baseline, files):
    model = prepare.BOARDS[board][0]
    key = f"{model}/{case}"
    contract(project, model, EXPECTED[case])
    sources = {p.name: p.read_bytes() for p in project.iterdir()
               if p.is_file() and p.suffix in (".toml", ".c", ".h", ".rs")}
    inputs = {k: sha256(v).hexdigest() for k, v in sources.items()}
    print("Building", key, flush=True)
    result = check(project, False, EXPECTED[case])
    require(result["project"] == inputs, "packaged inputs differ from build inputs")
    ref = board + "-" + case
    require(all(baseline["runs"][ref][k] == result[k] for k in ("elf", "config", "project")),
            key + " differs from the board baseline")
    result["reference"] = ref
    result.update(check(project, True, EXPECTED[case]))
    files.update({key + "/" + name: data for name, data in sources.items()})
    for name in common["ARTIFACTS"]:
        files[key + "/prebuilt/" + name] = (project / ".ss/build" / name).read_bytes()
    for name in (k for k in files if k.startswith(key + "/")):
        public_data(name, files[name])
    print(f"PASS {key}  Flash {result['flash']:,} B  RAM {result['ram']:,} B  {result['qemu']}",
          flush=True)
    return key, result


def readme(results):
    rows = []
    for key, row in sorted(results.items()):
        model, case = key.split("/")
        rows.append(f"|{model}|[{case}]({key}/prebuilt/report.md)|{row['flash']:,}|{row['ram']:,}"
                    f"|{row['qemu']}|{row['theorems']}|")
    return f"""# SSRTOS {release.VERSION} · Protected 工程

先打开芯片目录里的 `pipeline`。三个独立应用每 60 个节拍各有 20 个节拍的窗口。C 产生 12 位样本，Rust 计算均值，另一个 C 应用读取 State 并检查前 16 帧，覆盖输入回绕。仿真应以零故障结束。目标上继续运行，可通过调试符号观察 `s_pipeline` 的样本数、最近均值和错误编号。三板目标都做过短时实测，条件和数值见同版 SDK 的 `docs/acceptance/PIPELINE.md`。

`records` 用于故障与通信验收。C 发布 64 字节消息，Rust 应用在第 5 帧故意触发一次异常。监督应用检查队列、共享 State、失效消息和其他应用的后续进展。预期故障恰为一次，不能把这个工程当作零故障入门模板。

|芯片|工程与目标报告|Flash 有效 B|预留 RAM B|QEMU 结束条件|目标 Lean 定理数|
|---|---|---:|---:|---|---:|
{chr(10).join(rows)}

## 使用

1. 在配好工具链的完整 Windows SDK 中运行 `. .\\scripts\\env.ps1`。将工作目录切到本包选定的工程目录，或在 SSStudio 直接打开含两个 TOML 的目录。
2. 依次执行 `ss build .`、`ss verify .`、`ss test .` 和 `ss verify . --simulation`。新制品写入 `.ss`。更改应用后先运行影响分析并重新复核。`prebuilt` 仅包含原始目标 ELF、HEX、BIN、镜像清单和报告。
3. `results.json` 分列目标及代理仿真 ELF 摘要。每份目标的 ELF、配置和源文件摘要须与同版 SDK 对应记录相同。`tests/acceptance/validation` 下的 `firmware.json` 记录 `records`，`pipeline.json` 记录 `pipeline`。历史板测细节见 `docs/acceptance`。本次打包没有接触硬件。`sha256.json` 仅用于核对文件内容。

采用内部时钟，Flash 始于 0x08000000，布局为 128 KiB。无应用 GPIO 输出。仅在确认板型、供电、接线、负载隔离并允许覆盖固件后使用。仿真使用代理机，模型只覆盖给定前提。这里没有证明硬件最坏时间、用户应用正确性或整机安全性。
"""


def main():
    require(__debug__, "use Python without -O to enable flash layout assertions")
    baseline = reference_data()
    files, rows = {}, {}
    with tempfile.TemporaryDirectory(prefix="ss-protected-") as tmp:
        for board in common["BOARDS"]:
            for case, path in projects(board, Path(tmp).resolve()).items():
                key, row = collect(board, case, path, baseline, files)
                rows[key] = row
    require(len(rows) == len(EXPECTED) * len(common["BOARDS"]), "missing projects")
    files["README.md"] = readme(rows).encode("utf-8")
    files["results.json"] = encode(dict(schema=1, version=release.VERSION, mode="Protected",
                                        baseline_revision=baseline["revision"],
                                        demo_revision=baseline["demo_revision"], projects=rows))
    files["sha256.json"] = encode({k: sha256(v).hexdigest() for k, v in files.items()})
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / (NAME + ".zip")
    with tempfile.TemporaryDirectory(prefix="ss-demo-", dir=dist) as tmp:
        archive = Path(tmp) / out.name
        release.write_zip(archive, NAME, files)
        with ZipFile(archive) as package:
            require(len(package.namelist()) == len(files) and all(
                package.read(NAME + "/" + key) == data for key, data in files.items()), "archive mismatch")
        archive.replace(out)
    digest = sha256(out.read_bytes()).hexdigest()
    out.with_suffix(".zip.sha256").write_text(f"{digest}  {out.name}\n", encoding="ascii", newline="\n")
    print(f"PASS {len(rows)} projects, {len(files)} files, {out}  {digest}")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Protected board build failed: {error}") from None
