"""Build or verify the local, source-inclusive Windows x64 engineering kit."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import tomllib
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import dependencies
import kit_layout as layout
import sdk_bundle as sdk
from kit_layout import require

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
DISTRIBUTION = {"dist/" + f for f in BINARIES + STUDIO + (VSIX,)}
NOTICE_FILES = {"notices/rust/COPYRIGHT-library.html", "notices/rust/licenses/MIT.txt",
                "notices/rust/licenses/Apache-2.0.txt"}
# Baseline entry points. All regular source blobs in the requested Git revision
# are included and cross-checked below, also for future templates and tests.
TEMPLATES = {"minimal", "control_loop", "services", "telemetry", "firmware_check", "realtime",
             "bus", "shell", "stepped_io", "protected_memory", "protected_records"}
SOURCES = {
    "LICENSE", "THIRD_PARTY.md", layout.WITHHELD, layout.BUNDLER, "Cargo.toml", "Cargo.lock", "README.md", "examples/README.md", "arch/arm/entry.S",
    "proof/lakefile.toml", "proof/lake-manifest.json", "proof/lean-toolchain",
    "proof/SSCalendar.lean", "kernel/tests/calendar_model.rs", "tests/acceptance/calendar_model.py",
    "proof/SSProof.lean", "proof/SSMeter.lean", "proof/SSDma.lean", "proof/SSRealtime.lean",
    "scripts/env.ps1", "scripts/build-boards.py", "scripts/build-release.ps1", "scripts/kit_layout.py",
    "scripts/check-release.py", "scripts/release.py", "scripts/check-review.py", "scripts/dependencies.py",
    "scripts/check-port-sources.py", "scripts/check-studio.ps1", "scripts/check-vscode.ps1",
    "tools/cli/src/main.rs", "tools/verify/src/main.rs", "tools/profiles/protected-v1.toml",
    "tools/port/svd.py", "tools/vscode/sdk_docs.py", "tools/vscode/LICENSE.txt", "tools/vscode/test/host.cjs",
    "tools/frontend/package-lock.json", "docs/dependencies.json", "docs/DEPENDENCIES.md",
    "docs/API_INDEX.md", "docs/TEST_REPORT.md", "docs/WINDOWS.md", "docs/REVIEW.md", "docs/REVIEW.html", "docs/EXAMPLE_RESULTS.md",
    "tests/hardware/runner.py", "tests/host/cli_help.py", "tests/host/project_entry.py", "tests/host/packages.py", "tests/host/pattern.c",
    "tests/host/kit.py", "tests/host/all_examples.py", "tests/assurance/requirements-win.lock",
    "tests/assurance/requirements.txt", "tests/assurance/results/examples.json", "tests/performance/review.py",
    "tests/performance/results/examples.json", "tests/performance/example_report.py",
    "tests/acceptance/README.md", "tests/acceptance/replay.py", "tests/acceptance/history.py",
    "tests/acceptance/ledger.json", "tests/assurance/results/index.json",
    "tests/hardware/stand/lock_recovery/system.toml", "tests/hardware/stand/quota/system.toml",
    "tests/hardware/accept.py", "tests/hardware/guard.py", "tests/hardware/prepare.py",
    "tests/hardware/rollover.py", "tests/hardware/swd.py",
    "tests/acceptance/meter_model.py", "tests/acceptance/dma_model.py", "tests/acceptance/dma_model.rs",
    "tests/acceptance/dma_glue.py", "examples/protected_records/records.h", "examples/protected_records/candidate.rs",
    "examples/stepped_io/console.rs", "examples/stepped_io/flash.c",
    "examples/driver/README.md", "examples/driver/driver.toml", "examples/driver/echo.h",
    "examples/driver/loop.c", "examples/driver/echo.c", "examples/driver/pattern.c",
} | {f"examples/{template}/{file}.toml" for template in TEMPLATES for file in ("system", "hardware")} \
  | {f"scripts/port_static/{module}.py" for module in ("__init__", "abi", "cross", "source", "timer", "types")} \
  | {f"sdk/schema/{schema}.schema.json" for schema in ("driver", "hardware", "system")}
REQUIRED = SOURCES | DISTRIBUTION | NOTICE_FILES | sdk.REQUIRED | {sdk.MANIFEST, 'website/release.json'}
MAX_KIT, MAX_MEMBER = 256 * 2**20, 64 * 2**20


def digest(data):
    return sha256(data).hexdigest()


def validate_name(name):
    require(name and name == PurePosixPath(name).as_posix() and not name.startswith("/")
            and not re.search(r'[\\:*?"<>|\x00-\x1f]', name), f"invalid kit path {name!r}")
    for part in name.split("/"):
        require(part.casefold() not in ("", ".", "..", ".git", ".ss", "node_modules", "__pycache__")
                and not part.endswith((" ", "."))
                and not re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", part),
                f"unsupported kit path {name!r}")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def source_snapshot(revision):
    # Check Git object modes and sizes before materialising any blob. Never
    # turn a symlink, submodule, ignored scratch tree or agent notes into SDK files.
    names = set()
    total = 0
    for entry in git("ls-tree", "-rlz", "--full-tree", revision).split(b"\0"):
        if not entry:
            continue
        meta, raw = entry.split(b"\t", 1)
        mode, kind, _, size = meta.split()
        name = raw.decode("utf-8")
        validate_name(name)
        require(kind == b"blob" and mode in (b"100644", b"100755"), "not a source file " + name)
        total += int(size)
        require(int(size) <= MAX_MEMBER and total <= MAX_KIT, "source snapshot too large")
        if name != "AGENTS.md":
            layout.source_name(name)
            names.add(name)
    require(SOURCES <= names, "missing SDK sources " + str(sorted(SOURCES - names)))
    with ZipFile(BytesIO(git("archive", "--format=zip", revision))) as src:
        files = {entry.filename: src.read(entry) for entry in src.infolist()
                 if not entry.is_dir() and entry.filename != "AGENTS.md"}
    require(names == files.keys() and len({n.casefold() for n in names}) == len(names),
            "Git archive differs from SDK sources")
    banned = layout.withheld(files.__getitem__)
    layout.license_texts(files.__getitem__)
    for name, data in files.items():
        layout.eligible(name, data, banned)
        layout.public_data(name, data)
    return files


def source_files():
    require(not git("status", "--porcelain", "--untracked-files=all"),
            "build a kit only from a committed source snapshot")
    revision = git("rev-parse", "HEAD").decode().strip()
    return revision, source_snapshot(revision)


def binary_files(output_dir=DEST.parent):
    def read(folder, name):
        path = ROOT / folder / name
        require(path.resolve() == path and path.stat().st_size <= MAX_MEMBER,
                "redirected or oversized output " + name)
        data = path.read_bytes()
        if name.endswith(".exe"):
            cargo = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
            layout.check_build_paths(name, data, ROOT, cargo)
        return data

    files = {"dist/" + exe: read("target/release", exe) for exe in BINARIES}
    for name in STUDIO:
        files["dist/" + name] = read("tools/studio/out", name)
    files["dist/" + VSIX] = read(output_dir, VSIX)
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


def check_contents(info, names, read):
    require(info["schema"] == 1 and info["version"] == VERSION
            and re.fullmatch(r"[0-9a-f]{40}", info["git"])
            and info["host"] == "windows-x64" and info["role"] == "engineering"
            and info["modes"] == ["Standard", "Protected"], "incorrect manifest identity")
    require(names == info["files"].keys() and REQUIRED <= names, "incomplete kit")
    require(len({name.casefold() for name in names | {MANIFEST}}) == len(names) + 1,
            "case-insensitive collision")
    banned = layout.withheld(read)
    layout.license_texts(read)
    for name in names:
        validate_name(name)
        if name not in DISTRIBUTION | {sdk.CONFIG, sdk.MANIFEST} and not name.startswith(("notices/", "registry/")):
            layout.source_name(name)
        content = read(name)
        layout.eligible(name, content, banned)
        require(info["files"][name] == dict(sha256=digest(content), bytes=len(content)),
                "changed kit file " + name)
        if name != "dist/" + VSIX:
            layout.public_data(name, content)
        if name.endswith(".exe") or name == "dist/WebView2Loader.dll":
            layout.windows_x64(name, content)
        if name.startswith("notices/") or name.startswith("dist/"):
            require(content, "empty kit asset " + name)
    layout.notice_sources(names, read)
    sdk.verify(names,read,info['git'])
    layout.extension(read("dist/" + VSIX), VERSION, read)


def check_installed(root):
    # Re-check only the files owned by the kit. Owner-created projects and
    # generated outputs are outside manifest scope. No Git or SDK binary needed.
    root = root.resolve()
    total = 0

    def read(name):
        path = root / name
        require(path.resolve() == path and path.stat().st_size <= MAX_MEMBER,
                "redirected or oversized installed file " + name)
        return path.read_bytes()

    info = json.loads(read(MANIFEST))
    for name in info["files"]:
        validate_name(name)
        total += (root / name).stat().st_size
        require(total <= MAX_KIT, "kit exceeds expected size")
    check_contents(info, set(info["files"]), read)
    return info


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
            require(total <= MAX_KIT and entry.file_size <= MAX_MEMBER,
                    "kit exceeds expected size")
            require(name not in entries, "duplicate archive member")
            entries[name] = entry
        require(MANIFEST in entries, "missing kit manifest")
        info = json.loads(kit.read(entries.pop(MANIFEST)))
        check_contents(info, set(entries), lambda name: kit.read(entries[name]))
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


def build(dest=DEST):
    revision, files = source_files()
    files.update(binary_files(dest.parent))
    files.update(license_files())
    sdk.prepare(files,revision)
    require(revision == git("rev-parse", "HEAD").decode().strip() and not git("status", "--porcelain"),
            "source snapshot changed during packaging")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ss-package-", dir=dest.parent) as tmp:
        path = Path(tmp) / dest.name
        write_archive(path, revision, files)
        info = verify(path)
        checksum = digest(path.read_bytes())
        sidecar = path.with_suffix(".zip.sha256")
        sidecar.write_text(f"{checksum}  {dest.name}\n", encoding="ascii", newline="\n")
        path.replace(dest)
        sidecar.replace(dest.with_suffix(".zip.sha256"))
    return info, checksum


def checksum_for(path):
    body = path.with_suffix(".zip.sha256").read_text(encoding="ascii").strip()
    require(re.fullmatch("[a-f0-9]{64}  " + re.escape(path.name), body), "incorrect checksum file")
    return body[:64]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify local ZIP and SHA-256")
    mode.add_argument("--check-installed", action="store_true", help="check files against this unpacked SDK manifest")
    mode.add_argument("--check-sources", action="store_true", help="preflight clean Git sources without building")
    parser.add_argument("--output-dir", type=Path, help="directory for the VSIX, Windows archive and checksum")
    args = parser.parse_args()
    if args.output_dir is not None and (args.check_sources or args.check_installed):
        parser.error("--output-dir only applies to packaging or --check")
    dest = DEST if args.output_dir is None else args.output_dir.resolve() / DEST.name
    if args.check_sources:
        revision, files = source_files()
        print(f"PASS {len(files)} SDK source files, revision {revision}")
        raise SystemExit(0)
    if args.check_installed:
        info = check_installed(ROOT)
        print(f"PASS {len(info['files'])} installed SDK files, revision {info['git']}")
        raise SystemExit(0)
    if args.check:
        checksum = checksum_for(dest)
        info = verify(dest, expected=checksum)
    else:
        info, checksum = build(dest)
    print(f"PASS {dest.name}, {len(info['files'])} files, revision {info['git']}, SHA-256 {checksum}")
