"""Assemble one offline R1 kit from the three verified Windows archives."""
import argparse
from collections import Counter
from html import escape
from io import BytesIO
import json
from pathlib import Path
import platform
import re
import runpy
import sys
from zipfile import ZipFile
import zlib

import release
from kit_layout import require

ROOT = release.ROOT
sys.path.insert(0, str(ROOT / "tests/acceptance"))
import minimal_bench

BOARDS = runpy.run_path(str(Path(__file__).with_name("check-boards.py")))
NAME = f"SSRTOS-{release.VERSION}-R1-windows-x64"
GRADES = ("PASS", "FAIL", "UNKNOWN", "N/A")


def encode(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def read_archive(archive, scope):
    checksum = release.checksum_for(archive)
    raw = archive.read_bytes()
    require(release.digest(raw) == checksum, "unexpected archive digest")
    manifest = None
    if scope == "sdk":
        manifest = release.verify(archive, expected=checksum)
    else:
        body = BOARDS["read_pack"](archive, archive.stem)
        count, matches = BOARDS["check_files"](body, scope)
        require(matches == count, "unmatched example")
    with ZipFile(BytesIO(raw)) as zipped:
        files = {i.filename: zipped.read(i) for i in zipped.infolist()}
    require(release.digest(archive.read_bytes()) == checksum, "archive changed during verification")
    info = dict(file=archive.name, sha256=checksum, bytes=len(raw), entries=len(files))
    return manifest, info, files


def same_member(root, name, archived):
    local = root / name
    if not local.is_file():
        return False
    data = local.read_bytes()
    if data == archived:
        return True
    # Git archives store LF for the JSON evidence. A Windows checkout can be
    # clean with CRLF. Only the exact committed blob may vindicate this case.
    if not (name.startswith("tests/acceptance/") and name.endswith(".json")
            and (root / ".git").exists() and b"\r" not in archived
            and data.replace(b"\r\n", b"\n") == archived):
        return False
    return (release.git("status", "--porcelain", "--", name) == b""
            and release.git("show", "HEAD:" + name) == archived)


def same_inputs(files):
    # Use our verification code, never code from an unverified release.
    # Evidence, templates and the generated viewer must belong to this source.
    prefix = release.BASENAME + "/"
    for name, body in files.items():
        if name.startswith(prefix):
            path = name[len(prefix):]
            if path.startswith(("tests/acceptance/", "docs/acceptance/", "scripts/", "examples/")):
                require(same_member(ROOT, path, body), "use the matching SDK for " + path)
    for path in ("scripts/check-portable.py", "scripts/portable-guide.txt", "scripts/build-portable.py",
                 "docs/acceptance/MINIMAL.md", "docs/acceptance/index.html"):
        require(prefix + path in files, "incomplete SDK " + path)


def load_report(files):
    raw = files[release.BASENAME + "/docs/acceptance/index.html"].decode()
    blocks = re.findall(r'<script type="application/json" id="evidence">(.+?)</script>', raw)
    require(len(blocks) == 1, "missing report data")
    report = json.loads(blocks[0])
    require(len(report["groups"]) == 2 and all(g and all(row["status"] in GRADES for row in g)
                                               for g in report["groups"]), "invalid report grades")
    return report


def samples(files, models):
    cases = {}
    for scope in ("standard", "protected"):
        pack = BOARDS[scope]
        mode = scope.title()
        names = pack["CASES"] if scope == "standard" else pack["EXPECTED"]
        for model in models:
            for name in names:
                key = f"{model}/{name}"
                path = pack["NAME"] + "/" + key
                image = json.loads(files[path + "/prebuilt/image.json"])
                require(image["mode"] == mode and key not in cases, "duplicate example or wrong mode")
                cases[key] = dict(path=path, mode=mode, flash=image["flash"]["programmed_bytes"],
                                  ram=image["ram"]["loaded_or_reserved"], elf=image["elf_sha256"],
                                  bin=image["bin_sha256"], config=image["configuration_sha256"],
                                  expected_qemu={"records": "RESULT 0 FAULTS 1", "minimal": "TICKS 3"}
                                  .get(name, "RESULT 0 FAULTS 0"))
    require(len(cases) == 15, "this R1 page expects three P0 boards and five templates")
    return cases


def assessment(groups):
    grades, gaps = [], []
    score = Counter()
    for section, title, group in zip(("FUNCTIONS", "PROTECTION"), ("功能", "保护"), groups, strict=True):
        counts = Counter(row["status"] for row in group)
        score.update(counts)
        cells = "".join(f"<td>{counts[status]}</td>" for status in GRADES)
        anchor = "@acc/" + section + ".md"
        grades.append(f'<tr><th scope="row"><a href="{anchor}">{title}</a></th>{cells}</tr>')
        for row in group:
            if row["status"] == "FAIL":
                key = row["key"]
                require(re.fullmatch(r"[FP][0-9]+", key), "wrong requirement ID")
                gaps.append(f'<li><a href="{anchor}#{key.lower()}">{key}</a>'
                            f'<span>{escape(row["criterion"])}</span></li>')
    panel = '<h3>明确未通过的项目</h3><ul class="gaps">' + "".join(gaps) + "</ul>" if gaps else ""
    panel += (f'<p class="note">另有 {score["UNKNOWN"]} 项证据不足，{score["N/A"]} 项在当前范围不适用。'
              '实测峰值不代表硬件时间上界。每项的适用范围和剩余工作见验收报告。</p>')
    return "".join(grades), panel, score.total()


def board_cards(report, observations):
    cards = []
    for item in report["boards"]:
        code, model, short = item["code"], item["model"], item["short"]
        require(code in BOARDS["standard"]["BOARDS"] and model == BOARDS["standard"]["prepare"].BOARDS[code][0]
                and short == model[5:9], "wrong board identity")
        delta = (item.get("timing") or {}).get("us")
        if isinstance(delta, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", delta):
            delta = (delta.rstrip("0").rstrip(".") if "." in delta else delta) + " µs"
        else:
            delta = "UNKNOWN"
        lo, hi = observations[code]["restored"]
        cards.append(f'<div class="box"><div class="row"><h3><a href="@acc/{short}.md">{model} ↗</a></h3>'
                     f'<small>{escape(item["cpu"])}</small></div><p>基线 <strong>{len(item["runs"])}</strong> 项'
                     f' · D16 <strong>{delta}</strong></p>'
                     f'<small>写回后数据流　{lo} → {hi} 帧</small></div>')
    return "".join(cards)


def links(items):
    result = []
    for scope, desc in (("sdk", "Windows x64"), ("Standard", "Standard · 九个工程"),
                        ("Protected", "Protected · 六个工程")):
        item = items[scope]
        path = Path(item["file"]).stem
        result.append(f'<div class="pack"><div><h3><a href="{path}/">{path}</a></h3>'
                      f'<small>{desc} · 原始压缩包 {item["bytes"] / 1048576:.2f} MiB</small>'
                      f'<details><summary>查看原始 ZIP 的 SHA-256</summary><code>{item["sha256"]}</code></details>'
                      f'</div><a class="subline" href="{path}/README.md">使用说明 ↗</a></div>')
    return "".join(result)


def render(info, report):
    page = Path(__file__).with_name("portable-guide.txt").read_text(encoding="utf8")
    grades, gaps, total = assessment(report["groups"])
    document = release.BASENAME + "/docs"
    values = {"rev": info["git"][:7], "total": total, "grades": grades, "gaps": gaps,
              "boards": board_cards(report, info["observations"]),
              "baseline": sum(len(b["runs"]) for b in report["boards"]),
              "packages": links(info["packages"]), "packer": escape(info["packer"]),
              "projectData": json.dumps(info["applications"], sort_keys=True, separators=(",", ":"))
              .replace("<", r"\u003c"), "acc": document + "/acceptance", "docs": document, "sdk": release.BASENAME}
    for name, value in values.items():
        require("@" + name in page, "unsupported guide field " + name)
        page = page.replace("@" + name, str(value))
    return page.encode("utf8")


def collect(parent):
    files, packages = {}, {}
    manifest = None
    for scope, source in (("sdk", release.BASENAME), ("Standard", BOARDS["standard"]["NAME"]),
                          ("Protected", BOARDS["protected"]["NAME"])):
        metadata, index, contents = read_archive(parent / (source + ".zip"), scope)
        packages[scope] = index
        if scope == "sdk":
            same_inputs(contents)
            manifest = metadata
        require(files.keys().isdisjoint(contents), "overlapping components")
        files.update(contents)
    require(manifest is not None, "missing SDK manifest")
    report = load_report(files)
    model_names = [row["model"] for row in report["boards"]]
    observed = minimal_bench.review(minimal_bench.replay.read(minimal_bench.SAVED))
    require(report["revision"] == minimal_bench.replay.read(minimal_bench.INPUTS)["firmware_inputs"],
            "report and example firmware have different provenance")
    info = dict(schema="ssrtos-portable-v1", git=manifest["git"], version=manifest["version"],
                firmware_revision=report["revision"], packages=packages, applications=samples(files, model_names),
                observations=observed, packer=f"Python {platform.python_version()} / zlib {zlib.ZLIB_RUNTIME_VERSION}")
    files["START.html"] = render(info, report)
    files["check-files.py"] = files[release.BASENAME + "/scripts/check-portable.py"]
    files["PORTABLE.json"] = encode(info)
    files["SHA256SUMS.txt"] = "".join(release.digest(body) + "  " + path + "\n"
                                     for path, body in sorted(files.items())).encode("utf8")
    return info, files


def write(output, files, check):
    stream = BytesIO()
    release.write_zip(stream, NAME, files)
    content = stream.getvalue()
    path = output / (NAME + ".zip")
    side = path.with_suffix(".zip.sha256")
    digest = release.digest(content)
    if check:
        require(release.checksum_for(path) == digest and path.read_bytes() == content,
                "portable archive or compression environment differs")
    else:
        require(output.is_dir() and not path.exists() and not side.exists(), "choose a fresh output in an existing directory")
        with path.open("xb") as dst:
            dst.write(content)
        with side.open("x", encoding="ascii", newline="\n") as dst:
            dst.write(f"{digest}  {path.name}\n")
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dir", type=Path, default=release.DEST.parent, help="three ZIPs and SHA-256 files")
    parser.add_argument("--output", type=Path, help="existing destination folder, default is the input folder")
    parser.add_argument("--check", action="store_true", help="compare an existing ZIP without replacing it")
    args = parser.parse_args()
    info, files = collect(args.dir.resolve())
    digest = write((args.output or args.dir).resolve(), files, args.check)
    print("PASS", NAME, len(files), "files", info["git"], "SHA-256", digest)


if __name__ == "__main__":
    main()
