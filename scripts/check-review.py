"""Replay archived results and check fresh Standard projects. No probe or serial access."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BASIC = ("minimal", "control_loop", "services")
EXTRA = ("telemetry", "firmware_check")


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


def check_project(name, work, tools, env):
    suffix = ".exe" if os.name == "nt" else ""

    def invoke(exe, *args):
        result = subprocess.run([tools / (exe + suffix), *args], cwd=work, env=env,
                                capture_output=True, stdin=subprocess.DEVNULL, timeout=360)
        if result.returncode:
            detail = (result.stdout + result.stderr).decode("utf-8", "replace")[-1800:]
            raise ValueError(f"{name}: {exe} {args[0]} exited {result.returncode}\n{detail}")
        return json.loads(result.stdout)

    def cli(*args):
        reply = invoke("ss", *args, "--json")
        ensure(reply["ok"], str(reply))
        return reply["data"]

    folder = work / "用户工程 with space" / ("Check_" + name)
    cli("new", folder, name)
    cfg = cli("validate", folder)["system"]
    ensure(cfg["name"] == folder.name and cfg["mode"] == "Standard", f"{name}: wrong project")
    for action in ("build", "test"):
        simulation = action == "test"
        output = cli(action, folder)
        checked = cli("verify", folder, *(["--simulation"] if simulation else []))
        linked = invoke("ss-verify", folder, "simulation" if simulation else "build")
        ensure(output["image"] == checked["image"] == linked["outcome"] == "IMAGE_CONSISTENT"
               and all(linked[k] == checked[k] for k in ("elf_sha256", "bin_sha256"))
               and checked["verification"]["status"] == "PASS" and checked["mode"] == linked["mode"]
               and linked["simulation"] == checked["simulation"] == simulation,
               f"{name} {action}: independent verification")
        if not simulation:
            flash, ram = output["flash_programmed"], output["ram_reserved"]
            ensure(linked["flash"]["programmed_bytes"] == flash > 0
                   and linked["ram"]["loaded_or_reserved"] == ram > 0, f"{name}: size mismatch")
            print(f"PASS {name}  Flash {flash:,} B  RAM {ram:,} B  ELF {checked['elf_sha256'][:16]}", flush=True)
        else:
            log = output["simulation"]
            if name == "control_loop":
                ensure("ENTRY QEMU exec,nochain" in log and all(f"THREAD {i} pc=" in log for i in range(2)),
                       "incomplete timed thread entry evidence")
            terminal = "TICKS 3" if name == "minimal" else "RESULT 0 FAULTS 0"
            ensure(log and log.splitlines()[-1] == terminal, f"{name}: expected {terminal}")
            print(f"PASS {name}  QEMU  {terminal}", flush=True)
    # Without --execute the CLI only prepares an identification plan.
    plan = cli("identify", folder, "--adapter", "cmsis-dap")
    ensure(plan["dry_run"] and not plan["writes"], "unexpected hardware operation")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--records-only", action="store_true", help="only replay records, no toolchain required")
    group.add_argument("--all-services", action="store_true", help="also build and test telemetry and firmware_check")
    parser.add_argument("--assurance", action="store_true", help="also check historical A26 result files")
    parser.add_argument("--history", action="store_true", help="also replay A26 in its pinned Git tree")
    args = parser.parse_args()
    start = time.monotonic()
    env = dict(os.environ, SSRTOS_SDK=str(ROOT))
    env.pop("SSRTOS_CLI", None)
    for script in ("review.py", "example_report.py"):
        subprocess.run([sys.executable, ROOT / "tests/performance" / script, "--check"],
                       cwd=ROOT, env=env, check=True)
    subprocess.run([sys.executable, ROOT / "tests/acceptance/replay.py"], cwd=ROOT, env=env, check=True)
    if args.assurance or args.history:
        argv = ["--full"] if args.history else []
        subprocess.run([sys.executable, ROOT / "tests/acceptance/history.py", *argv], cwd=ROOT, env=env, check=True)
    names = ()
    if not args.records_only:
        tools = ROOT / ("dist" if (ROOT / "manifest.json").is_file() else "target/debug")
        for exe in ("ss", "ss-verify"):
            ensure((tools / (exe + (".exe" if os.name == "nt" else ""))).is_file(),
                   f"Missing {exe} in {tools}. Build both with cargo build --locked -p ss-cli -p ss-verify")
        names = BASIC + (EXTRA if args.all_services else ())
        with tempfile.TemporaryDirectory(prefix="ss-review-") as tmp:
            for name in names:
                check_project(name, Path(tmp).resolve(), tools, env)
    print(f"PASS review  {len(names)} fresh projects  {time.monotonic() - start:.1f} s  no board access", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Review failed: {error}") from None
