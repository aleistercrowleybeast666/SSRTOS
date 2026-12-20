"""Exercise a freshly extracted Windows SDK with real tools and no hardware."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import release as kit


def ensure(ok, why):
    if not ok:
        raise RuntimeError(why)


def smoke(archive, desktop, extension):
    with tempfile.TemporaryDirectory(prefix="ss-rel-") as temp:
        work = Path(temp).resolve()
        sdk = work / "套件 SDK"
        info = kit.verify(archive, expected=kit.checksum_for(archive), unpack=sdk)
        print(f"PASS unpacked {len(info['files'])} checked files at {sdk}", flush=True)
        env = dict(os.environ)
        for key in ("SSRTOS_CLI", "SSRTOS_SDK", "SSRTOS_STUDIO_DATA", "SSRTOS_EXTENSION_TEST"):
            env.pop(key, None)
        # Neither executable nor templates should come from the source checkout.
        path = [p for p in env["PATH"].split(os.pathsep)
                if p and not Path(p).resolve().is_relative_to(kit.ROOT)]
        tools = sdk / "dist"
        env["PATH"] = os.pathsep.join([str(tools), *path])

        def invoke(*args, error=False, limit=360):
            r = subprocess.run(args, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=limit)
            if bool(r.returncode) != error:
                raise RuntimeError(f"{args} returned {r.returncode}: "
                                   + (r.stdout+r.stderr).decode("utf-8", "replace")[-1800:])
            return r.stdout

        def cli(*args, code=None):
            out = json.loads(invoke(tools / "ss.exe", *args, "--json", error=bool(code)))
            if code:
                ensure(not out["ok"] and out["code"] == code, "expected " + code)
                return
            ensure(out["ok"], str(out))
            return out["data"]

        ensure(cli("version")["version"] == kit.VERSION, "unexpected CLI")
        ensure(Path(cli("doctor")["sdk"]).samefile(sdk), "SDK resolution escaped the kit")
        templates = {e["id"] for e in cli("catalog")["templates"]}
        expected = {p.parent.name for p in (sdk / "examples").glob("*/system.toml")}
        ensure(templates == expected and {"minimal", "control_loop", "services", "telemetry", "firmware_check", "realtime"} <= templates, "incomplete catalog")
        print(f"PASS SDK relocation and {len(templates)} templates", flush=True)
        invoke("python", sdk/"tests/host/cli_help.py", "--cli", tools/"ss.exe")
        invoke("python", sdk/"tools/vscode/sdk_docs.py", "--check", "--vsix", tools/kit.VSIX)
        invoke("python", sdk/"tests/performance/review.py", "--check")
        invoke("python", sdk/"tests/performance/example_report.py", "--check")
        print("PASS offline review rebuilt from archived evidence", flush=True)
        for name in ("minimal", "control_loop", "services", "telemetry", "firmware_check"):
            folder = work / "用户工程 with space" / ("Check_" + name)
            cli("new", folder, name)
            ensure(cli("validate", folder)["system"]["name"] == folder.name, "wrong project")
            for action in ("build", "test"):
                simulation = action == "test"
                output = cli(action, folder)
                checked = cli("verify", folder, *(["--simulation"] if simulation else []))
                linked = json.loads(invoke(tools/"ss-verify.exe", folder, "simulation" if simulation else "build"))
                ensure(output["image"] == checked["image"] == linked["outcome"] == "IMAGE_CONSISTENT"
                       and linked["elf_sha256"] == checked["elf_sha256"] and not checked["hardware_verified"]
                       and checked["simulation"] == simulation, f"{name} {action} independent verification")
                if simulation:
                    if name == "control_loop":
                        ensure("ENTRY QEMU exec,nochain" in output["simulation"]
                               and all(f"THREAD {i} pc=" in output["simulation"] for i in range(2)),
                               "incomplete timed thread entry evidence")
                    terminal = "TICKS 3" if name == "minimal" else "RESULT 0 FAULTS 0"
                    ensure(output["simulation"].splitlines()[-1] == terminal, f"{name} expected {terminal}")
                print("PASS", name, action, checked["elf_sha256"][:16], flush=True)
            plan = cli("identify", folder, "--adapter", "cmsis-dap")
            ensure(plan["dry_run"] and not plan["writes"], "unexpected hardware operation")
        cli("build", sdk/"examples/protected_memory", code="SS403")
        p = work / "Timing"
        cli("new", p, "realtime")
        for flags in ([], ["--check"]):
            cli("realtime", p, "--strict", "--require-latency", *flags)
        print("PASS dry runs, Protected refusal, Lean proof and evidence replay", flush=True)
        if desktop:
            invoke("pwsh", "-NoProfile", "-File", sdk/"scripts/check-studio.ps1",
                   "-Exe", tools/"SSStudio.exe", "-NativeOnly")
            print("PASS WebView2 native self-test", flush=True)
        if extension:
            invoke("pwsh", "-NoProfile", "-File", sdk/"scripts/check-vscode.ps1")
            print("PASS isolated VS Code install and host checks", flush=True)
        print("PASS portable Windows SDK", info["git"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", default=kit.DEST, type=Path)
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--vscode", action="store_true")
    args = parser.parse_args()
    smoke(args.archive.resolve(), args.desktop, args.vscode)
