"""Wrap a verified Windows SDK in a relocatable SSStudio folder. Never register or publish it."""
import argparse
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile

import release as kit
import studio_setup
from kit_layout import require

SOURCE = kit.ROOT / "tools/studio/Portable"
EXE = "SSStudio.exe"
ROOT = "SSStudio/"
ASSOCIATE = b"""@echo off
setlocal DisableDelayedExpansion
start "" /wait "%~dp0SSStudio.exe" --associate
if errorlevel 1 (
  echo Unable to register .ssrtos. Check Windows Default apps and the sdk folder.
  pause
  exit /b 1
)
echo This account can now open .ssrtos projects in SSStudio.
pause
""".replace(b"\n", b"\r\n")


def extras(revision):
    help_text = f"""SSStudio   Windows x64   {kit.VERSION}   {revision[:12]}

完整解压后，双击 SSStudio.exe。请把 sdk 文件夹和程序放在一起。
把工程的 .ssrtos、system.toml、hardware.toml 或工程文件夹拖到程序上就能打开。
需要双击工程文件时，运行一次 Associate.cmd。只为当前用户关联 .ssrtos。
移动便携目录后重新运行 Associate.cmd。删除前可在此处用 PowerShell 解除关联。
  .\\SSStudio.exe --unassociate
旧工程可在 TOML 页点「生成 .ssrtos」。新建工程自动生成。
桌面需要 .NET Framework 4.8 和 WebView2 Runtime。编译和仿真所需工具另配。
SDK 使用说明和许可见 sdk\\docs\\WINDOWS.md、sdk\\LICENSE、sdk\\THIRD_PARTY.md。

Extract everything, keep sdk beside SSStudio.exe and double-click the executable.
Drop a project folder, a .ssrtos file or either project TOML onto SSStudio.exe.
Optional: run Associate.cmd once per user to open .ssrtos files by double-click.
Repeat after moving the portable folder. Remove with .\\SSStudio.exe --unassociate.
Older projects can use Create .ssrtos on the TOML page. New projects include it.
Requires .NET Framework 4.8 and WebView2 Runtime. Compilers and simulators are separate.
See sdk\\docs\\WINDOWS.md, sdk\\LICENSE and sdk\\THIRD_PARTY.md.
"""
    return {"README.txt": help_text.replace("\n", "\r\n").encode("utf-8-sig"),
            "Associate.cmd": ASSOCIATE}


def sdk_files(archive):
    expected = kit.checksum_for(archive)
    info = kit.verify(archive, expected=expected)
    with ZipFile(archive) as z:
        files = {"sdk/" + name: z.read(kit.BASENAME + "/" + name)
                 for name in [*info["files"], kit.MANIFEST]}
    require(kit.digest(archive.read_bytes()) == expected, "SDK changed during packaging")
    return info["git"], files


def verify(path, payload, expected):
    require(kit.digest(path.read_bytes()) == expected, "portable checksum mismatch")
    with ZipFile(path) as z:
        names = {ROOT + name for name in [EXE, *payload]}
        require(names == set(z.namelist()) and len(names) == len(z.infolist()), "portable inventory mismatch")
        for item in z.infolist():
            name = item.filename[len(ROOT):]
            require(item.external_attr >> 28 == 8 and item.file_size <= kit.MAX_MEMBER, "invalid file " + name)
            if name != EXE:
                require(z.read(item) == payload[name], "SDK or portable resource changed " + name)
        launcher = z.read(ROOT + EXE)
        kit.layout.windows_x64(EXE, launcher)
        kit.layout.public_data(EXE, launcher)
        kit.layout.check_build_paths(EXE, launcher, kit.ROOT, path.parent)
    return len(names)


def compile_launcher(work, files):
    icon = work / "studio.ico"
    icon.write_bytes(files["sdk/dist/studio.ico"])
    # Share the editor's product identity and file version in Explorer.
    sources = [SOURCE / "Launcher.cs", SOURCE / "Association.cs", studio_setup.HOST / "Assembly.cs"]
    fixture = SOURCE / "AssociationFixture.cs"
    for src in [*sources, fixture, studio_setup.HOST / "app.manifest", Path(__file__).resolve(),
                kit.ROOT / "scripts/studio_setup.py"]:
        name = src.relative_to(kit.ROOT).as_posix()
        require(files["sdk/" + name] == src.read_bytes(), "use the SDK checkout for " + name)
    studio_setup.compile_windows(sources, work / EXE, icon, {})
    # This fixture uses a disposable test key. It never touches file associations.
    test = work / "AssociationTest.exe"
    studio_setup.compile_windows([*sources, fixture], test, icon, {},
                                 entry="SSStudioPortable.AssociationFixture")
    subprocess.run([test], check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)


def build(out, revision, files):
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"SSStudio-Portable-{kit.VERSION}-{revision[:7]}-windows-x64.zip"
    with tempfile.TemporaryDirectory(prefix="ss-portable-", dir=out) as temp:
        work = Path(temp)
        compile_launcher(work, files)
        pending = work / path.name
        kit.write_zip(pending, ROOT[:-1], {EXE: (work / EXE).read_bytes(), **files})
        digest = kit.digest(pending.read_bytes())
        verify(pending, files, digest)
        checksum = pending.with_suffix(".zip.sha256")
        checksum.write_text(f"{digest}  {path.name}\n", encoding="ascii", newline="\n")
        pending.replace(path)
        checksum.replace(path.with_suffix(".zip.sha256"))
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", type=Path, required=True, help="verified Windows SDK with .zip.sha256")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--out", type=Path, help="output directory (default: SDK sibling portable/)")
    group.add_argument("--check", type=Path, help="compare an existing portable archive against the SDK")
    args = parser.parse_args()
    git, contents = sdk_files(args.archive)
    contents.update(extras(git))
    package = args.check or build(args.out or args.archive.parent / "portable", git, contents)
    count = verify(package, contents, kit.checksum_for(package))
    print("PASS SSStudio portable", package, git, count, "files, unsigned local kit")
