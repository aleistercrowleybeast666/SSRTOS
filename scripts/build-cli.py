"""Build ss and ss-verify into target/debug. Keep Windows GNU link outputs on an ASCII path."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def install_pair(output, dest, tools):
    dest.mkdir(parents=True, exist_ok=True)
    if dest.resolve() != dest:
        raise SystemExit("Use a local target/debug directory without redirection.")
    with tempfile.TemporaryDirectory(dir=dest, prefix=".staged-") as tmp:
        stage = Path(tmp)
        for name in tools:
            shutil.copy2(output / "debug" / name, stage / name)
        saved, added = [], []
        try:
            for name in tools:
                target, backup = dest / name, stage / (name + ".prev")
                if target.exists():
                    if not target.is_file() or target.resolve() != target:
                        raise ValueError("unexpected host output path " + name)
                    target.replace(backup)
                    saved.append((backup, target))
            for name in tools:
                (stage / name).replace(dest / name)
                added.append(dest / name)
        except BaseException:
            for path in added:
                path.unlink()
            for backup, target in saved:
                backup.replace(target)
            raise


def compile_at(target):
    subprocess.run(["cargo", "build", "--locked", "-p", "ss-cli", "-p", "ss-verify",
                    "--target-dir", str(target)], cwd=ROOT, check=True)


def build(work_root=None):
    dest = ROOT / "target/debug"
    suffix = ".exe" if os.name == "nt" else ""
    tools = ["ss" + suffix, "ss-verify" + suffix]
    if not work_root and (os.name != "nt" or str(ROOT).isascii()):
        compile_at(dest.parent)
    else:
        base = (work_root or Path(tempfile.gettempdir())).resolve()
        if not str(base).isascii() or not base.is_dir():
            raise SystemExit("Pass --work-root with an existing writable ASCII directory for Cargo outputs.")
        with tempfile.TemporaryDirectory(dir=base, prefix="ss-cli-") as scratch:
            output = Path(scratch)
            compile_at(output)
            install_pair(output, dest, tools)
    if not all((dest / name).is_file() for name in tools):
        raise SystemExit("Unexpected host target. Select the host toolchain when building CLI tools.")
    print("PASS host tools", dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-root", type=Path, help="existing ASCII temporary directory, e.g. D:/Build")
    build(parser.parse_args().work_root)
