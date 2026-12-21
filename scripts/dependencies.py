"""Offline dependency inventory for the source tree and release package."""
import argparse
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import re
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs/dependencies.json"
READABLE = ROOT / "docs/DEPENDENCIES.md"
ESP = ROOT / "scripts/requirements-esp.txt"
LOCK = ROOT / "Cargo.lock"
FRONTEND = ROOT / "tools/frontend/package-lock.json"
WEBVIEW = ROOT / "scripts/ui-tools.ps1"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def cargo(*args):
    return subprocess.check_output(["cargo", *args, "--locked", "--offline"], cwd=ROOT)


def graph(*packages, features=False):
    args = [arg for p in packages for arg in ["-p", p]]
    if features:
        args.append("--all-features")
    tree = cargo("tree", *args, "--target", "all", "--edges", "normal,build", "--prefix", "none",
                 "--format", "{p}").decode("utf-8")
    return {(str(n), str(v)) for n, v in re.findall(r"(?m)^([\w-]+) v([^\s]+)", tree)}


def crates():
    packages = json.loads(cargo("metadata", "--format-version", "1", "--all-features"))["packages"]
    locked = tomllib.loads(LOCK.read_text(encoding="utf-8"))["package"]
    index = {(p["name"], p["version"]): p for p in locked if "source" in p}
    cli = graph("ss-cli", "ss-verify")
    ext = graph("ss-extensions", features=True)
    results, notices = [], {}
    for p in sorted(packages, key=lambda r: (r["name"], r["version"])):
        if not p["source"]:
            continue
        name, version = p["name"], p["version"]
        key = (name, version)
        entry = index.pop(key)
        require(entry["source"] == p["source"] == "registry+https://github.com/rust-lang/crates.io-index"
                and re.fullmatch("[0-9a-f]{64}", entry["checksum"]) and p["license"],
                "missing source, checksum or declared license for " + name)
        uses = [label for label, group in (("cli", cli), ("optional", ext)) if key in group]
        results.append(dict(name=name, version=version, uses=uses or ["locked"], license=p["license"],
                            sha256=entry["checksum"], source=f"https://crates.io/crates/{name}/{version}",
                            upstream=p["repository"]))
        root = Path(p["manifest_path"]).parent
        paths = []
        for f in root.iterdir():
            if not re.match(r"(?i)^(?:licen[sc]e|unlicense|copyright|notice|copying)", f.name):
                continue
            paths.extend(f.rglob("*") if f.is_dir() else [f])
        for f in sorted(paths):
            if not f.is_file():
                continue
            require(not f.is_symlink() and f.resolve().is_relative_to(root.resolve()), "redirected notice")
            rel = f.relative_to(root).as_posix()
            notices[f"cargo/{name}-{version}/{rel}"] = f.read_bytes()
        if key == ("void", "1.0.2"):
            # This version declares MIT in Cargo.toml and README, but the
            # crate omitted the license file. Keep the upstream text intact.
            rel = "licenses/void-1.0.2/LICENSE-MIT"
            raw = (ROOT / "docs" / rel).read_bytes()
            require(p["license"] == "MIT" and entry["checksum"] ==
                    "6a02e4885ed3bc0f2de90ea6dd45ebcbb66dacffe03547fadbb0eeae2770887d"
                    and hashlib.sha256(raw).hexdigest() ==
                    "cdc52ff9219a75ecc314567c862e31a369afe276ee75884f4211cf8cbacd2667",
                    "unexpected void license or version")
            notices[f"cargo/{name}-{version}/LICENSE-MIT"] = raw
            results[-1]["notice_source"] = (
                "https://github.com/reem/rust-void/blob/a6e061227f47ba8798b7e828ed0ac4e25382eb15/LICENSE-MIT")
        require(any(k.startswith(f"cargo/{name}-{version}/") for k in notices),
                "no local license text for " + name)
    require(not index, f"unresolved Cargo packages {list(index)}")
    return results, notices


def npm():
    locked = json.loads(FRONTEND.read_bytes())["packages"]
    direct = locked[""]["devDependencies"]
    entries = []
    for path, package in sorted(locked.items()):
        if not path:
            continue
        name = path.rsplit("node_modules/", 1)[1]
        require(package["resolved"].startswith("https://registry.npmjs.org/")
                and package["integrity"].startswith("sha512-") and package.get("license"),
                f"missing npm data for {path}")
        entries.append(dict(name=name, version=package["version"], license=package["license"],
                            integrity=package["integrity"], direct=name in direct,
                            source=f"https://www.npmjs.com/package/{name}/v/{package['version']}"))
    require(direct == {r["name"]: r["version"] for r in entries if r["direct"]}, "npm direct versions")
    return entries


def canonical(name):
    return re.sub("[-_.]+", "-", name).lower()


def python_tools(site):
    # On a machine without the optional ESP environment, reuse the captured
    # metadata only if name, version, source and package digest still match.
    if site:
        installed = {canonical(d.name): d for d in metadata.distributions(path=[str(site)])}
    else:
        recorded = {e["name"]: e for e in json.loads(SNAPSHOT.read_bytes())["esptool"]}
    entries = []
    for line in ESP.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([\w.-]+)==([\w.]+) --hash=sha256:([a-f0-9]{64})", line)
        require(match is not None, "invalid pinned Python requirement")
        name, version, digest = match.groups()
        base = dict(name=name, version=version, sha256=digest,
                    source=f"https://pypi.org/project/{name}/{version}/")
        if site:
            dist = installed[canonical(name)]
            require(version == dist.version, f"unexpected ESP tool version for {name}")
            m = dist.metadata
            license_text = m.get("License-Expression") or m.get("License")
            if not license_text or len(license_text) > 100:
                labels = [s.split(" :: ")[-1] for s in m.get_all("Classifier", [])
                          if s.startswith("License :: ")]
                license_text = " / ".join(labels) or (license_text or "").strip().split("\n")[0]
            require(license_text and len(license_text) <= 100, "missing ESP metadata " + name)
            base["license"] = license_text.strip()
        else:
            item = recorded[name]
            require(all(item[k] == v for k, v in base.items()) and item["license"],
                    "update licenses with --esp-site for " + name)
            base["license"] = item["license"]
        entries.append(base)
    require(len(entries) == len({r["name"] for r in entries}), "duplicate Python package")
    return entries


def review_tools():
    base = ROOT / "tests/assurance"
    pins = (base / "requirements.txt").read_text(encoding="ascii").splitlines()
    locked = (base / "requirements-win.lock").read_text(encoding="ascii").splitlines()
    require(len(pins) == len(locked) == len(set(pins)), "review inventory mismatch")
    result = []
    for line in locked:
        match = re.fullmatch(r"(tree-sitter(?:-rust|-c)?)==([0-9.]+) --hash=sha256:([0-9a-f]{64})", line)
        require(match is not None, "unexpected review dependency")
        name, version, digest = match.groups()
        require(f"{name}=={version}" in pins, "review lock and portable pins differ")
        path = f"licenses/{name}-{version}/LICENSE"
        notice = (ROOT / "docs" / path).read_bytes()
        require(b"MIT License" in notice, "review dependency license needs review")
        result.append(dict(name=name, version=version, license="MIT", wheel_sha256=digest,
                           notice=path, notice_sha256=hashlib.sha256(notice).hexdigest(),
                           source=f"https://pypi.org/project/{name}/{version}/"))
    require(len(set(row["name"] for row in result)) == len(pins), "duplicate review dependency")
    return result


def webview():
    text = WEBVIEW.read_text(encoding="utf-8")
    version = re.search(r"\$WebVersion = '([\d.]+)'", text)[1]
    sha = re.search(r"\$WebHash = '([A-Fa-f0-9]{64})'", text)[1].lower()
    return dict(name="Microsoft.Web.WebView2", version=version, sha256=sha,
                source=f"https://www.nuget.org/packages/Microsoft.Web.WebView2/{version}",
                license="Microsoft WebView2 SDK LICENSE.txt / NOTICE.txt")


def render(data):
    out = ["# 第三方依赖", "",
           "以下条目来自锁文件、包清单和已安装的外部工具元数据。"
           "版本和许可名按上游声明记录。文件摘要与来源见[机器可读清单](dependencies.json)。"
           "版本变化后需重新生成。自研组件的使用条件由项目所有者决定。", "",
           "## Rust 构建图", "",
           "`cli` 包含命令行工具及独立复核器的正常依赖和构建依赖。`optional` 为启用所有应用扩展时的依赖。"
           "列表合并各目标条件，包括过程宏和构建工具。它不表示所有依赖都会链接进单份固件。"
           "默认内核不链接第三方 RTOS。二进制工具包的 `notices/cargo` 目录保留上游许可文件。",
           "void 1.0.2 的 crate 只声明了 MIT。项目另行保存并校验[上游原文]"
           "(https://github.com/reem/rust-void/blob/a6e061227f47ba8798b7e828ed0ac4e25382eb15/LICENSE-MIT)。"]
    for key, title in (("cargo", None), ("npm", "前端开发与测试"),
                       ("webview", "桌面运行组件"), ("esptool", "可选 ESP 镜像构建工具"),
                       ("review", "源码复核工具")):
        if title:
            out += ["", "## " + title, ""]
        if key == "npm":
            out.append("包含 npm 锁定的各平台可选构建器。包中不附带 node_modules。")
        if key == "webview":
            out.append("SSStudio 随附 WebView2 SDK 的运行库和两份上游声明，操作系统需提供 WebView2 Runtime。")
        if key == "review":
            out.append("仅供主机源码分析。已按 [Windows CPython 3.14 x64 锁文件](../tests/assurance/requirements-win.lock) "
                       "核对 PyPI wheel 摘要。跨平台版本见[依赖声明](../tests/assurance/requirements.txt)。这些工具不链接进固件。")
        if key == "esptool":
            out.append("CPython 3.14 x64 参考工具环境。包中不附带 Python 解释器及这些工具。")
        out += ["", "| 来源 | 版本 | 许可标识或文件 | 范围 |", "|---|---|---|---|"]
        for row in data[key]:
            scope = {"cargo": ", ".join(row.get("uses", [])),
                     "npm": "直接" if row.get("direct") else "传递或平台可选",
                     "webview": "SSStudio", "esptool": "ESP", "review": "源码复核"}.get(key)
            out.append(f'| [{row["name"]}]({row["source"]}) | {row["version"]} | {row["license"]} | {scope} |')
    out += ["", "## 可选文件系统输入", "",
            "本地显式提供的 FatFs R0.12c（STM32CubeH7 1.12.1，ChaN 模块许可）和 littlefs 2.11.2（BSD-3-Clause）"
            "不随 SDK 分发，仅在选用相应工程时编入固件。见[范围与许可](../community/storage/README.md)和"
            "[逐文件固定摘要](../tests/hardware/media_fixture.py)。",
            "", "## 复核", "",
            "运行 `python scripts/dependencies.py --check`，从本地 Cargo 缓存和锁文件重算。"
            "更新 ESP 环境时向 `--esp-site` 传入 esptool 环境的 `Lib/site-packages`，以重新读取分发包元数据。"
            "需要联网准备的 Cargo 包可预先运行 `cargo fetch --locked`。", "",
            "交叉工具链、操作系统、QEMU、Lean、调试器和编辑器独立安装。"
            "版本和准备方式见[入门](../README.md)、[移植](PORTING.md)、[多核与 ESP](MULTICORE.md)及[测试报告](TEST_REPORT.md)。"
            "Lean 项目使用工具链的标准库，未配置第三方 Lake 包。"]
    return "\n".join(out) + "\n"


def collect(site=None):
    rust, notices = crates()
    require(not json.loads((ROOT / "proof/lake-manifest.json").read_bytes())["packages"],
            "Lake dependencies require inventory entries")
    external = {"schema": 1, "cargo": rust, "npm": npm(), "webview": [webview()], "esptool": python_tools(site),
                "review": review_tools()}
    return external, notices


def process(check, site=None):
    data, notices = collect(site)
    for path, text in ((SNAPSHOT, json.dumps(data, indent=2, ensure_ascii=False) + "\n"),
                       (READABLE, render(data))):
        if check:
            require(path.read_text(encoding="utf-8") == text, f"stale {path.name}")
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
    print("PASS", ", ".join(f"{len(data[k])} {k}" for k in ("cargo", "npm", "webview", "esptool", "review")),
          f"and {len(notices)} Cargo license files")
    return notices


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--esp-site", type=Path)
    args = parser.parse_args()
    process(args.check, args.esp_site)
