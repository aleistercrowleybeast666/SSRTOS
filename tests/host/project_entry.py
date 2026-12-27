"""Offline tests for new, relocated and pre-marker SSRTOS projects."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MARKER = b"SSRTOS project v1\n"


def check(cli, sdk):
    with tempfile.TemporaryDirectory(prefix="ss-entry-") as work:
        base = Path(work)
        env = dict(os.environ, SSRTOS_SDK=str(sdk), SSRTOS_PROJECT_MODE="shared",
                   SSRTOS_HOME=str(base / "home"))

        def ask(*args, error=None):
            result = subprocess.run([cli, *args, "--json"], cwd=base, env=env,
                                    capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
            reply = json.loads(result.stdout)
            if error:
                assert result.returncode and not reply["ok"] and reply["code"] == error, reply
                return
            assert not result.returncode and reply["ok"], reply
            return reply["data"]

        project = base / "控制器 01"
        preview = ask("new", project, "minimal", "--preview")
        assert not project.exists() and preview["entry"] == project.name + ".ssrtos"
        ask("new", base / "other", "minimal", "--review", preview["review"], error="SS617")
        assert not (base / "other").exists()
        new = ask("new", project, "minimal", "--review", preview["review"])
        marker = project / new["entry"]
        assert new["entry"] == preview["entry"] and marker.read_bytes() == MARKER
        before = ask("editor", project)["revision"]
        project = project.rename(base / "moved & renamed")
        marker = project / marker.name
        assert ask("entry", project) == {"entry": str(marker.resolve()), "created": False}
        marker.unlink()
        created = ask("entry", project)
        marker = project / (project.name + ".ssrtos")
        assert created == {"entry": str(marker.resolve()), "created": True}
        assert marker.read_bytes() == MARKER and ask("editor", project)["revision"] == before
        marker = marker.rename(project / "Alias.SSRTOS")
        for content in (MARKER[:-1], MARKER[:-1] + b"\r\n"):
            marker.write_bytes(content)
            assert not ask("entry", project)["created"] and marker.read_bytes() == content
        dup = project / "other.ssrtos"
        dup.write_bytes(MARKER)
        ask("entry", project, error="SS016")
        assert dup.read_bytes() == MARKER
        dup.unlink()
        for content in (b"", b"../somewhere", b"X" * 65, MARKER + b"\x00"):
            marker.write_bytes(content)
            ask("entry", project, error="SS016")
            assert marker.read_bytes() == content
        marker.unlink()
        marker.mkdir()
        ask("entry", project, error="SS016")
        assert not any(marker.iterdir())
        marker.rmdir()
        (project / "system.toml").unlink()
        ask("entry", project, error="SS013")
        assert not list(project.glob("*.ssrtos"))
    print("PASS project entry review, relocation, legacy migration, unchanged config and conflicts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "target/debug/ss")
    parser.add_argument("--sdk", type=Path, default=ROOT)
    args = parser.parse_args()
    check(args.cli.resolve(), args.sdk.resolve())
