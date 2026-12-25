"""Offline replay of relocated CLI -> HSI board tests. --prepare never programs a board."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

import alpha_support as c
from alpha_support import require
import alpha_delta
import desktop
import delta31

DATA = c.RECORDS / "installed.json"
CURRENT = c.RECORDS / "installed34.json"
PROFILES = ("f407ve", "h743zi")


def prepare(archive, work):
    expected = c.read(desktop.CURRENT)
    desktop.check(expected, fresh=True)
    ref, _ = delta31.load()
    require(c.digest(archive) == expected["preflight"], "preflight changed")
    work.mkdir(exist_ok=False)
    sdk = work / "SDK"
    info = desktop.release.verify(archive, unpack=sdk)
    tools = sdk / "dist"
    env = desktop.SMOKE["environment"](tools)

    def run(*args):
        p = subprocess.run(args, cwd=work, stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=300)
        require(not p.returncode, (p.stdout + p.stderr).decode("utf8", "replace")[-800:])
        return p.stdout

    def ss(*args):
        result = json.loads(run(tools / "ss.exe", *args, "--json"))
        require(result["ok"], "command failed " + args[0])
        return result["data"]

    require(info["git"] == expected["git"] and Path(ss("doctor")["sdk"]).samefile(sdk), "escaped SDK")
    for board in PROFILES:
        project = work / board
        model = c.prepare.BOARDS[board][0]
        key = board + "-core-hsi"
        ss("new", project, "minimal", "--mcu", model)
        ss("validate", project)
        require(c.files(project).keys() == {"hardware.toml", "system.toml", "blink.c"}
                and c.config(project)[0]["mcu"] == model, "unexpected template")
        # Edit only a fresh, generated starter. Use the fixture under the installed SDK.
        fixture = Path(run(sys.executable, sdk / "tests/hardware/clock_bench.py", board, "core").decode().strip())
        require(fixture.resolve().is_relative_to(sdk / "target")
                and c.files(fixture) == ref["runs"][key]["project"], "different example")
        (project / "blink.c").rename(project / "core.c")
        for name in ("core.c", "system.toml", "hardware.toml"):
            shutil.copyfile(fixture / name, project / name)
        ss("validate", project)
        ss("build", project)
        v = ss("verify", project)
        run(tools / "ss-verify.exe", project, "build")
        elf = c.digest(project / ".ss/build/firmware.elf")
        require(elf == v["elf_sha256"] == ref["runs"][key]["elf"] and v["verification"]["status"] == "PASS",
                "unmatched image")
        print("PREPARED", board, model, elf[:16], flush=True)
    run(sys.executable, sdk / "scripts/release.py", "--check-installed")


def collect(work, observations):
    info = desktop.release.check_installed(work / "SDK")
    cli = {k: v["sha256"] for k, v in info["files"].items() if k in ("dist/ss.exe", "dist/ss-verify.exe")}
    boards = {b: c.physical.collect(work / b, observations / b, sdk=work / "SDK") for b in PROFILES}
    return dict(git=info["git"], cli=cli, boards=boards)


def check(data, *, fresh=False):
    ref, _ = delta31.load() if fresh else alpha_delta.load()
    installed = c.read(desktop.CURRENT if fresh else desktop.DATA)
    desktop.check(installed, fresh=fresh)
    require(data["git"] == installed["git"] and data["boards"].keys() == set(PROFILES if fresh else c.BOARDS)
            and data["cli"] == {p: installed["assets"][p]["sha256"] for p in ("dist/ss.exe", "dist/ss-verify.exe")},
            "tool identity")
    for board, row in data["boards"].items():
        c.physical.clock(board, "core", "hsi", row)
        key = board + "-core-hsi"
        old, extra = ref["runs"][key], ref["extra"][key]
        src = row["source"]
        require(row["program"]["elf"] == old["elf"] and row["program"]["config"] == old["config"]
                and src["sdk"] == installed["sdk"] == c.identity(ref["sdk"])
                and all(src[k] == old["source"][k] for k in ("inputs", "kernel", "toolchain"))
                and src["normalized"]["canonical"] == extra["route"]["canonical"]
                and row["bin"] == extra["bin"] and row["hex"] == extra["hex"]
                and c.replay.utc(row["program"]["observed_utc"]) > c.replay.utc(installed["observed"]),
                "different firmware or time " + board)
        print("PASS", board, old["elf"][:16], row["observation"]["delta"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", type=Path, help="local preflight ZIP")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--collect", type=Path, help="private, adapter-redacted JSON directory")
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--candidate", action="store_true", help="also replay the newer two-board trial")
    args = parser.parse_args()
    require(not (args.prepare and args.collect) and (not args.save or args.collect), "choose one action")
    if args.prepare:
        prepare(args.prepare.resolve(), args.work.resolve())
    else:
        check(c.read(DATA))
        if args.collect or args.candidate:
            record = collect(args.work.resolve(), args.collect) if args.collect else c.read(CURRENT)
            check(record, fresh=True)
            if args.save:
                c.write_new(CURRENT, record)
