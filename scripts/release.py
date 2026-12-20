"""Build or verify the local, source-inclusive Windows x64 engineering kit."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import tomllib
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import dependencies

ROOT = dependencies.ROOT
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))["workspace"]["package"]["version"]
BASENAME = "SSRTOS-" + VERSION + "-windows-x64"
DEST = ROOT / "dist" / (BASENAME + ".zip")
MANIFEST = "manifest.json"
BINARIES = ("ss.exe", "ss-verify.exe")
STUDIO = ("SSStudio.exe", "WebView2Loader.dll", "Microsoft.Web.WebView2.Core.dll",
          "Microsoft.Web.WebView2.WinForms.dll", "WebView2-LICENSE.txt", "WebView2-NOTICE.txt",
          "web/index.html", "web/studio.js", "web/studio.css", "studio.ico", "logo.png")
VSIX = f"ssrtos-{VERSION}.vsix"
REQUIRED = {"dist/" + f for f in BINARIES + STUDIO + (VSIX,)} | {
    "Cargo.toml", "Cargo.lock", "README.md", "scripts/env.ps1", "arch/arm/entry.S",
    "proof/lakefile.toml", "tests/hardware/runner.py", "examples/minimal/system.toml",
    "tools/cli/src/main.rs", "docs/TEST_REPORT.md", "docs/DEPENDENCIES.md",
    "docs/WINDOWS.md", "notices/rust/COPYRIGHT-library.html",
    "docs/REVIEW.md", "docs/REVIEW.html", "tests/performance/review.py", "scripts/check-review.py",
    "examples/control_loop/system.toml", "examples/services/system.toml", "scripts/build-boards.py",
    "docs/EXAMPLE_RESULTS.md", "tests/performance/results/examples.json", "tests/performance/example_report.py",
}


def require(condition, why):
    if not condition:
        raise ValueError(why)


def digest(data):
    return sha256(data).hexdigest()


def validate_name(name):
    require(name and name == PurePosixPath(name).as_posix() and not name.startswith("/")
            and not re.search(r'[\\:*?"<>|\x00-\x1f]', name), f"invalid kit path {name!r}")
    for part in name.split("/"):
        require(part not in ("", ".", "..", ".git", ".ss", "node_modules", "__pycache__")
                and not part.endswith((" ", "."))
                and not re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", part),
                f"unsupported kit path {name!r}")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def source_files():
    require(not git("status", "--porcelain", "--untracked-files=all"),
            "build a kit only from a committed source snapshot")
    revision = git("rev-parse", "HEAD").decode().strip()
    archive = git("archive", "--format=zip", revision)
    with ZipFile(BytesIO(archive)) as src:
        files = {i.filename: src.read(i) for i in src.infolist() if not i.is_dir()}
    require(all(not name.startswith(("target/", "dist/")) for name in files), "unexpected tracked build directory")
    return revision, files


def binary_files():
    files = {"dist/" + exe: (ROOT / "target/release" / exe).read_bytes() for exe in BINARIES}
    for name in STUDIO:
        files["dist/" + name] = (ROOT / "tools/studio/out" / name).read_bytes()
    vsix = (ROOT / "dist" / VSIX).read_bytes()
    with ZipFile(BytesIO(vsix)) as archive:
        package = json.loads(archive.read("extension/package.json"))
        require(package["version"] == VERSION, "VSIX and SDK versions differ")
        for name in ("web/index.html", "web/studio.css", "web/studio.js"):
            require(archive.read("extension/out/" + name) == files["dist/" + name],
                    f"VSIX and SSStudio do not share {name}")
    files["dist/" + VSIX] = vsix
    return files


def license_files():
    notices = dependencies.process(True)
    rust = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()) / "share/doc/rust"
    notices["rust/COPYRIGHT-library.html"] = (rust / "COPYRIGHT-library.html").read_bytes()
    for file in sorted((rust / "licenses").glob("*.txt")):
        notices["rust/licenses/" + file.name] = file.read_bytes()
    require("rust/licenses/MIT.txt" in notices and "rust/licenses/Apache-2.0.txt" in notices,
            "install rust-docs for this Rust toolchain before packaging")
    return {"notices/" + k: v for k, v in notices.items()}


def write_archive(path, revision, files):
    require(MANIFEST not in files and REQUIRED <= files.keys(),
            "missing or conflicting kit file: " + str(sorted(REQUIRED - files.keys())))
    hashes = {name: dict(sha256=digest(data), bytes=len(data)) for name, data in sorted(files.items())}
    info = dict(schema=1, version=VERSION, git=revision, host="windows-x64",
                role="engineering", modes=["Standard","Protected"], files=hashes)
    body = (json.dumps(info, indent=2, ensure_ascii=False) + "\n").encode()
    write_zip(path, BASENAME, {**files, MANIFEST: body})


def write_zip(path, base, files):
    """Use the same member order, permissions and timestamp in both local kits."""
    validate_name(base)
    require("/" not in base and files, "invalid archive root or empty file set")
    require(len({name.casefold() for name in files}) == len(files), "case-insensitive collision")
    for name in files:
        validate_name(name)
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(files.items()):
            entry = ZipInfo(base + "/" + name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (0o100755 if name.endswith(".exe") else 0o100644) << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)


def verify(path, *, expected=None, unpack=None):
    if expected is not None:
        require(digest(path.read_bytes()) == expected, "archive digest mismatch")
    with ZipFile(path) as kit:
        entries = {}
        total = 0
        for entry in kit.infolist():
            name = entry.filename
            validate_name(name)
            require(name.startswith(BASENAME + "/") and entry.external_attr >> 28 == 8,
                    "unexpected archive root or entry type")
            name = name[len(BASENAME)+1:]
            total += entry.file_size
            require(total <= 256 * 2**20 and entry.file_size <= 64 * 2**20,
                    "kit exceeds expected size")
            require(name not in entries, "duplicate archive member")
            entries[name] = entry
        require(len({s.casefold() for s in entries}) == len(entries), "case-insensitive collision")
        require(MANIFEST in entries, "missing kit manifest")
        info = json.loads(kit.read(entries.pop(MANIFEST)))
        require(info["schema"] == 1 and info["version"] == VERSION
                and re.fullmatch(r"[0-9a-f]{40}", info["git"])
                and info["host"] == "windows-x64" and info["role"] == "engineering"
                and info["modes"] == ["Standard","Protected"], "incorrect manifest identity")
        require(entries.keys() == info["files"].keys() and REQUIRED <= entries.keys(), "incomplete kit")
        for name, entry in entries.items():
            content = kit.read(entry)
            require(info["files"][name] == dict(sha256=digest(content), bytes=len(content)),
                    "changed kit file " + name)
        if unpack:
            target = Path(unpack)
            # Use a fresh directory. Never overlay a previous SDK or project.
            target.mkdir(exist_ok=False)
            for name in [*entries, MANIFEST]:
                out = target / name
                out.parent.mkdir(exist_ok=True, parents=True)
                with out.open("xb") as stream:
                    stream.write(kit.read(BASENAME + "/" + name))
        return info


def build():
    revision, files = source_files()
    files.update(binary_files())
    files.update(license_files())
    require(revision == git("rev-parse", "HEAD").decode().strip() and not git("status", "--porcelain"),
            "source snapshot changed during packaging")
    DEST.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ss-package-", dir=DEST.parent) as tmp:
        path = Path(tmp) / DEST.name
        write_archive(path, revision, files)
        info = verify(path)
        checksum = digest(path.read_bytes())
        sidecar = path.with_suffix(".zip.sha256")
        sidecar.write_text(f"{checksum}  {DEST.name}\n", encoding="ascii", newline="\n")
        path.replace(DEST)
        sidecar.replace(DEST.with_suffix(".zip.sha256"))
    return info, checksum


def checksum_for(path):
    body = path.with_suffix(".zip.sha256").read_text(encoding="ascii").strip()
    require(re.fullmatch("[a-f0-9]{64}  " + re.escape(path.name), body), "incorrect checksum file")
    return body[:64]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        checksum = checksum_for(DEST)
        info = verify(DEST, expected=checksum)
    else:
        info, checksum = build()
    print(f"PASS {DEST.name}, {len(info['files'])} files, revision {info['git']}, SHA-256 {checksum}")
