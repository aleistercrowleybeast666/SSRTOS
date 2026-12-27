"""Offline Explorer-to-editor regression. Uses the packaged CLI, no windows or real associations."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import release as kit
import studio_portable as portable
from kit_layout import require


def test(archive, package):
    revision, contents = portable.sdk_files(archive)
    contents.update(portable.extras(revision))
    portable.verify(package, contents, kit.checksum_for(package))
    with tempfile.TemporaryDirectory(prefix="ss-open-", dir=package.parent) as temp:
        base = Path(temp).resolve()
        with ZipFile(package) as z:
            z.extractall(base)
        studio = (base / "SSStudio").rename(base / "编辑器 & test")
        app = studio / "SSStudio.exe"
        sdk = studio / "sdk"
        cli = sdk / "dist/ss.exe"
        env = dict(os.environ, SSRTOS_HOME=str(base / "home"), SSRTOS_STUDIO_DATA=str(base / "cache"),
                   SSRTOS_SDK=str(base / "absent"), SSRTOS_PROJECT_MODE="embedded")
        env.pop("SSRTOS_CLI", None)

        def run(*words, ok=True):
            result = subprocess.run(words, cwd=base, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
            require((result.returncode == 0) == ok, f"exit {result.returncode} for {Path(words[0]).name} " +
                    (result.stderr or result.stdout).decode("utf8", "replace")[:350])
            return json.loads(result.stdout) if result.stdout else {}

        def ss(*words):
            return run(cli, *words, "--json")["data"]

        project = base / "空白 & 01"
        # Launcher's check flag dispatches to the real packaged desktop and ss editor.
        env["SSRTOS_SDK"] = str(sdk)
        made = ss("new", project, "minimal", "--embed-sdk", "--app-folders")
        marker = project / made["entry"]
        expect = ss("editor", project)["revision"]
        env["SSRTOS_SDK"] = str(base / "absent")

        def check(path):
            result = run(app, "--check-project", path)
            require(result["ok"] and result["page"] == "structure" and result["revision"] == expect and
                    Path(result["project"]).samefile(project) and Path(result["sdk"]).samefile(sdk),
                    "wrong project, SDK, page or revision")

        before = [project / name for name in ("hardware.toml", "system.toml", "ssrtos.lock")]
        original = [p.read_bytes() for p in before]
        for path in (marker, marker.relative_to(base), project, *before[:2]):
            check(path)
        require(original == [p.read_bytes() for p in before], "opening modified a project")
        project = project.rename(base / "搬移后 (02)")
        marker = project / marker.name
        check(marker)
        marker.unlink()
        check(project / "hardware.toml")
        require(not marker.exists(), "legacy open silently wrote a marker")
        env["SSRTOS_SDK"] = str(sdk)
        marker = Path(ss("entry", project)["entry"])
        require(marker.name == project.name + ".ssrtos", "legacy entry name")
        require(not ss("entry", project)["created"], "duplicate entry")
        env["SSRTOS_SDK"] = str(base / "absent")
        marker = marker.rename(project / "alias.SSRTOS")
        for valid in (b"SSRTOS project v1", b"SSRTOS project v1\r\n"):
            marker.write_bytes(valid)
            check(marker)
        for invalid in (b"", b"../somewhere", b"SSRTOS project v1\n\x00", b"0" * 65):
            marker.write_bytes(invalid)
            run(app, "--check-project", marker, ok=False)
            require(marker.read_bytes() == invalid, "rewrote malformed marker")
        marker.write_bytes(b"SSRTOS project v1\n")
        run(app, "--check-project", project / "ssrtos.lock", ok=False)
        run(app, "--check-project", project / "absent.ssrtos", ok=False)
        (project / "system.toml").rename(project / "saved")
        run(app, "--check-project", marker, ok=False)
        (project / "system.toml").write_bytes(b"broken = [")
        diagnostic = run(app, "--check-project", marker, ok=False)
        require(diagnostic.get("page") == "toml" and diagnostic.get("diagnostic"), "invalid TOML lost diagnostics")
    print("PASS portable host, structure, embedded SDK, both TOMLs, Unicode, relative path, moves and rejection")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--portable", type=Path, required=True)
    args = parser.parse_args()
    test(args.archive.resolve(), args.portable.resolve())
