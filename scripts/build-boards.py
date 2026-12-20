"""Build local Standard examples and board-specific images. No probe or serial access."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests/hardware"), str(ROOT / "tests/host")]
import prepare
from flash_layout import check_flash

VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))["workspace"]["package"]["version"]
NAME = f"SSRTOS-{VERSION}-boards"
TOOLS = ROOT / ("dist" if (ROOT / "manifest.json").is_file() else "target/debug")
SUFFIX = ".exe" if os.name == "nt" else ""
BOARDS = ("f407ve", "g474rc", "h743zi")
CASES = ("minimal", "control_loop", "services")
ARTIFACTS = ("firmware.elf", "firmware.hex", "firmware.bin", "image.json", "report.md")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def invoke(tool, *args):
    env = dict(os.environ, SSRTOS_SDK=str(ROOT))
    env.pop("SSRTOS_CLI", None)
    run = subprocess.run([TOOLS / (tool + SUFFIX), *args], env=env, cwd=ROOT, timeout=300,
                         stdin=subprocess.DEVNULL, capture_output=True)
    if run.returncode:
        raise ValueError((run.stdout + run.stderr).decode("utf-8", "replace")[-2000:])
    return json.loads(run.stdout)


def cli(*args):
    result = invoke("ss", *args, "--json")
    require(result["ok"], str(result))
    return result["data"]


def projects(board, work):
    # Reuse the board descriptions used in the control measurements, never target/boards.
    loop = prepare.prepare(board, "control_loop", work)
    little = work / (board + "-minimal")
    little.mkdir()
    for path in ("blink.c", "system.toml"):
        shutil.copyfile(ROOT / "examples/minimal" / path, little / path)
    shutil.copyfile(loop / "hardware.toml", little / "hardware.toml")
    return little, loop, prepare.prepare(board, "services", work)


def build(project, model, case):
    hw = tomllib.loads((project / "hardware.toml").read_text(encoding="utf-8"))
    cfg = tomllib.loads((project / "system.toml").read_text(encoding="utf-8"))
    require(hw["mcu"] == model and hw["board"] == "SWD-HSI" and hw["flash_bytes"] == 131072
            and not hw.get("devices") and not hw.get("pins") and cfg["mode"] == "Standard",
            "unexpected project configuration")
    for action in ("build", "test"):
        sim = action == "test"
        profile = "simulation" if sim else "build"
        result = cli(action, project)
        checked = cli("verify", project, *(["--simulation"] if sim else []))
        independent = invoke("ss-verify", project, profile)
        folder = project / ".ss" / profile
        image = json.loads((folder / "image.json").read_bytes())
        require(image == independent and image["outcome"] == checked["image"] == "IMAGE_CONSISTENT"
                and checked["status"] == result["status"] == "STANDARD"
                and not checked["hardware_verified"] and not image["verified_protected"]
                and checked["simulation"] == image["simulation"] == sim
                and all(image[k] == checked[k] for k in ("bin_sha256", "elf_sha256")),
                f"{model} {case} {action} verification failed")
        check_flash(folder, image["flash"])
        if sim:
            finish = "TICKS 3" if case == "minimal" else "RESULT 0 FAULTS 0"
            require(result["simulation"].splitlines()[-1] == finish, "unexpected simulation result")
        else:
            require(image["flash"]["base"] == 0x08000000, "unexpected Flash base")
            flash, ram = result["flash_programmed"], result["ram_reserved"]
    print(f"PASS {model} {case}  Flash {flash:,} B  RAM {ram:,} B  QEMU {finish}", flush=True)
    return f"|{model}|[{case}]({model}/{case}/prebuilt/report.md)|{flash:,}|{ram:,}|{finish}|"


def readme(rows):
    return f"""# SSRTOS {VERSION} · 三款开发板的 Standard 工程

可直接打开对应芯片下的工程目录。`hardware.toml` 与 `system.toml` 可由 SSStudio 读取。`prebuilt` 保留目标 ELF、HEX、BIN、资源报告与镜像清单。调试符号在 ELF 内。这里没有仿真固件。

|芯片|工程与资源报告|Flash 有效 B|预留 RAM B|QEMU 结束条件|
|---|---|---:|---:|---|
{chr(10).join(rows)}

- `minimal` 每 500 个节拍更新一次内存心跳。没有 LED 输出。
- `control_loop` 为 1 kHz 模拟闭环。额外启用 SSJ1 以记录最初 64 个任务，故占用大于关闭记录的普通模板。
- `services` 检查内存 Shell、消息、参数、日志、软件看门狗和应用重启。无需连接 UART。

本包使用内部时钟和 128 KiB Flash 布局，起始地址 0x08000000。应用不配置输出引脚，不操作 OLED、外部 Flash 或 ESP32。启动新固件会改变原有外设状态。请仅在接线和供电确认、负载隔离且允许覆盖原固件的匹配板卡使用。无自动烧录步骤。

使用完整 Windows SDK 配置环境，进入工程目录执行 `ss build .`、`ss verify .`、`ss test .` 和 `ss verify . --simulation`。新产物位于 `.ss`，不会改写 `prebuilt`。可用 PowerShell `Get-FileHash` 比对 `sha256.json` 的摘要。摘要只用于发现内容变化。

表中列出的是构建与代理机仿真结果。实板测试请参阅同版 SDK 的 `docs/CONTROL_LOOP.md` 和 `docs/SERVICES.md`，仅适用于其归档的镜像和条件。本包未验证物理最坏执行时间，未作安全认证。
"""


def main():
    require(__debug__, "run without -O for layout checks")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / (NAME + ".zip")
    files, rows = {}, []
    with tempfile.TemporaryDirectory(prefix="ss-board-") as tmp:
        for board in BOARDS:
            model = prepare.BOARDS[board][0]
            for case, path in zip(CASES, projects(board, Path(tmp).resolve()), strict=True):
                rows.append(build(path, model, case))
                key = f"{model}/{case}"
                for source in sorted(path.iterdir()):
                    if source.is_file() and source.suffix in (".toml", ".c", ".h"):
                        files[key + "/" + source.name] = source.read_bytes()
                for name in ARTIFACTS:
                    files[key + "/prebuilt/" + name] = (path / ".ss/build" / name).read_bytes()
    files["README.md"] = readme(rows).encode("utf-8")
    sums = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    files["sha256.json"] = (json.dumps(sums, sort_keys=True, indent=2) + "\n").encode()
    with tempfile.TemporaryDirectory(prefix="board-", dir=dist) as tmp:
        archive = Path(tmp) / out.name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
            for key, data in sorted(files.items()):
                package.writestr(NAME + "/" + key, data)
        with ZipFile(archive) as package:
            require(len(package.namelist()) == len(files) and all(
                package.read(NAME + "/" + key) == data for key, data in files.items()), "archive mismatch")
        archive.replace(out)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    out.with_suffix(".zip.sha256").write_text(f"{digest}  {out.name}\n", encoding="ascii", newline="\n")
    print(f"PASS {len(rows)} projects, {len(files)} files, {out}  {digest}")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Board build failed: {error}") from None
