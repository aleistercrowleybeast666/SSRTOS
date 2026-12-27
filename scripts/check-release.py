"""Exercise a freshly extracted Windows SDK. No probes, serial ports or programming."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import release as kit


def ensure(ok, why):
    if not ok:
        raise RuntimeError(why)


def environment(tools):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("SSRTOS_")}
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONOPTIMIZE", "CARGO_TARGET_DIR"):
        env.pop(key, None)
    path = [p for p in env["PATH"].split(os.pathsep)
            if p and not Path(p.strip('"')).resolve().is_relative_to(kit.ROOT)]
    env.update(PATH=os.pathsep.join([str(tools), *path]), CARGO_NET_OFFLINE="true", RUSTUP_AUTO_INSTALL="0",
               PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    return env


def check_catalog(sdk, catalog):
    templates = {item["id"]: item for item in catalog["templates"]}
    expected = {p.parent.name for p in (sdk / "examples").glob("*/system.toml")}
    ensure(len(templates) == len(catalog["templates"]) and kit.TEMPLATES <= expected == templates.keys(),
           "incomplete or duplicate official templates")
    ensure(Path(catalog["sdk"]).samefile(sdk) and catalog["version"] == kit.VERSION,
           "catalog is from another SDK")
    for name, item in templates.items():
        folder = sdk / "examples" / name
        system = tomllib.loads((folder / "system.toml").read_text(encoding="utf-8"))
        hardware = tomllib.loads((folder / "hardware.toml").read_text(encoding="utf-8"))
        ensure(item["mode"] == system["mode"] and item["mcu"] == hardware["mcu"], "wrong template " + name)
    ensure(templates["stepped_io"]["requires_board"] and not templates["protected_records"]["requires_board"],
           "wrong peripheral simulation requirements")
    return len(templates)


def check_community(cli, folder):
    cli("new", folder, "driver")
    system = folder / "system.toml"
    app = system.read_text("utf8").split("\npermissions =")[0].replace(
        '"loop.c", "echo.c", "pattern.c"', '"loop.c"')
    system.write_text(app, encoding="utf8", newline="\n")
    args = ("driver", "add", folder, "driver.toml", "--app", "probe")
    before = (folder / "system.toml").read_bytes()
    cli(*args, code="SS339")
    preview = cli(*args, "--grant")
    grant = {"device": "SPI1", "exclusive": True, "first": 0, "last": 0, "rights": ["read", "write"]}
    ensure(preview["applied"] is False and preview["app"] == "probe"
           and preview["added_permissions"] == [grant] and preview["package"]["license"] == "MIT"
           and (folder / "system.toml").read_bytes() == before, "community preview changed or over-granted")


def check_protected(output, checked, linked, simulation):
    verdict = checked["verification"]
    ensure(output["mode"] == checked["mode"] == linked["mode"] == "Protected"
           and output["status"] == checked["status"] == "PROTECTED"
           and output["image"] == checked["image"] == linked["outcome"] == "IMAGE_CONSISTENT"
           and checked["simulation"] == linked["simulation"] == simulation
           and output["lean_theorems"] == checked["lean_theorems"] > 0
           and verdict["scope"] == "artifact" and verdict["scopes"]["artifact"] == verdict["status"] == "PASS"
           and checked["impact"]["mandatory_checks"]
           and all(linked[k] == checked[k] for k in ("elf_sha256", "bin_sha256")),
           "Protected artifact verification or independent link inspection failed")
    if simulation:
        ensure(output["simulation"].splitlines()[-1] == "RESULT 0 FAULTS 4", "wrong protected_memory fault count")


def check_windows_paths(sdk, work, env):
    # A process with no globally installed Arm tools should behave like Studio.
    root = work / "本地工具 [1]"
    bins = [root / item for item in ("ArmGNU/14.3-rel1/bin", "OpenOCD/20250710-0.12.0/bin")]
    for folder in bins:
        folder.mkdir(parents=True)
    ps = r"""
$ErrorActionPreference = 'Stop'
$script = Join-Path $env:TEST_SDK 'scripts\env.ps1'
$env:Path = "$env:SystemRoot\System32"
$oldTemp = $env:TEMP
$root = $env:SS_TOOLS
$env:SS_TOOLS = "$root\missing"
. $script
if ($env:Path.Contains($root) -or $env:TEMP -ne $oldTemp) { throw 'Missing root' }
$env:SS_TOOLS = $root
. $script
$once = $env:Path
. $script
if ($once -cne $env:Path) { throw 'Duplicate tool paths' }
if ($env:SSRTOS_SDK -ne $env:TEST_SDK) { throw 'Incorrect SDK' }
if ((Get-Command ss.exe).Source -ne "$env:TEST_SDK\dist\ss.exe") { throw 'Incorrect CLI' }
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Write-Output $env:Path
"""
    result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", ps], cwd=work,
                            env=dict(env, TEST_SDK=str(sdk), SS_TOOLS=str(root)), timeout=60,
                            check=True, stdout=subprocess.PIPE)
    actual = result.stdout.decode("utf-8").strip().split(os.pathsep)
    expected = [sdk / "dist", sdk / "target/debug", *bins, Path(env["SYSTEMROOT"]) / "System32"]
    ensure([Path(item) for item in actual] == expected, "unexpected paths from env.ps1")
    print("PASS PowerShell tool discovery, missing root and repeat loading", flush=True)


def smoke(archive, desktop, extension, records_only=False, *, local_preview=False):
    with tempfile.TemporaryDirectory(prefix="ss-rel-") as temp:
        work = Path(temp).resolve()
        sdk = work / "套件 SDK"
        info = kit.verify(archive, expected=kit.checksum_for(archive), unpack=sdk)
        print(f"PASS unpacked {len(info['files'])} checked files", flush=True)
        tools = sdk / "dist"
        env = environment(tools)

        def invoke(*args, error=False, limit=360, run_env=None):
            r = subprocess.run(args, cwd=work, env=env if run_env is None else run_env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=limit)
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

        invoke(sys.executable, sdk / "scripts/release.py", "--check-installed")
        invoke(sys.executable, sdk / "tools/vscode/sdk_docs.py", "--check", "--vsix", tools / kit.VSIX)
        acceptance = sdk / "tests/acceptance"
        if local_preview:
            # The historical Alpha replay remains pinned to its original sources.
            import local_preview as preview
            bound, _ = preview.windows(archive, current=False)
            ensure(bound == info, "local preview changed after unpack")
            for check, args in (("scripts/alpha_rights.py", ()),
                                ("scripts/stm32_support.py", ("--check", "--cli", tools / "ss.exe")),
                                ("tests/engineering/support_table.py", ()),
                                ("scripts/stm32_modes.py", ("--check", "--cli", tools / "ss.exe")),
                                ("tests/engineering/board_device_receipts.py", ("--negative",)),
                                ("tests/engineering/port_evidence.py", ("--cli", tools / "ss.exe"))):
                invoke(sys.executable, sdk / check, *args)
            print("PASS local preview source, rights, STM32 starter tables and evidence controls. "
                  "HOLD. No Alpha lineage, hardware or publication claim.", flush=True)
        elif "tests/acceptance/scope.py" in info["files"]:
            for script, args in (
                ("board_delta", ("--check", "--negative")),
                ("protected_elf", ("--current", "--check")), ("host_evidence", ("--current",)),
                ("application_suite", ("--current", "--check")), ("measured", ("--check", "--negative")),
                ("protection_runs", ("--check", "--negative")),
            ):
                invoke(sys.executable, acceptance / (script + ".py"), *args)
            # The commands above cover the earlier board sessions. Bind these to the
            # shipped Alpha firmware and checked per-configuration changes.
            invoke(sys.executable, sdk / "scripts/check-alpha.py", limit=900)
            print("PASS scoped evidence, historical and current board records, applications and object checks",
                  flush=True)
        if records_only:
            output = invoke(sys.executable, sdk / "scripts/check-review.py", "--records-only", "--assurance")
            print(output.decode("utf-8").strip(), flush=True)
            print("PASS SDK manifest, documentation and records only", info["git"], flush=True)
            return

        ensure(cli("version")["version"] == kit.VERSION, "unexpected CLI")
        ensure(Path(cli("doctor")["sdk"]).samefile(sdk), "SDK resolution escaped the kit")
        count = check_catalog(sdk, cli("catalog"))
        invoke(sys.executable, sdk / "tests/host/cli_help.py", "--cli", tools / "ss.exe")
        if "tests/host/project_entry.py" in info["files"]:
            invoke(sys.executable, sdk / "tests/host/project_entry.py", "--cli", tools / "ss.exe")
        print(f"PASS SDK relocation, help, SDK discovery and {count} official templates", flush=True)
        if local_preview:
            # Host fixtures default to a developer checkout. Test the shipped tools
            # explicitly without changing the environment for discovery tests.
            harness = dict(env, SSRTOS_CLI=str(tools / "ss.exe"), SSRTOS_VERIFIER=str(tools / "ss-verify.exe"))
            for name in ("app_folders", "packages", "device_grants"):
                invoke(sys.executable, sdk / "tests/host" / (name + ".py"), run_env=harness)
            invoke(sys.executable, sdk / "scripts/prepare-structure.py", work / "MapExamples", "--shared")
            print("PASS installed application folders, driver manifests, grant fixtures and map examples", flush=True)
        check_community(cli, work / "Check_Driver")
        for template in ("protected_records", "stepped_io"):
            project = work / ("Check_" + template)
            cli("new", project, template)
            cli("validate", project)
            if template == "stepped_io":
                cli("test", project, code="SS512")
        print("PASS community permission preview, mixed C/Rust templates and board-only refusal", flush=True)

        output = invoke(sys.executable, sdk / "scripts/check-review.py", "--all-services", "--assurance", limit=1800)
        print(output.decode("utf-8", "replace").strip(), flush=True)
        protected = work / "Protected"
        cli("new", protected, "protected_memory")
        for command, profile in (("build", "build"), ("test", "simulation")):
            simulation = command == "test"
            generated = cli(command, protected)
            checked = cli("verify", protected, *(["--simulation"] if simulation else []))
            linked = json.loads(invoke(tools / "ss-verify.exe", protected, profile))
            check_protected(generated, checked, linked, simulation)
        print("PASS Protected artifact reports, independent inspection and four simulated faults", flush=True)
        timing = work / "Timing"
        cli("new", timing, "realtime")
        args = ("realtime", timing, "--strict", "--require-latency")
        result = cli(*args)
        ensure(result == cli(*args, "--check") and result["scope"] == "CONDITIONAL_MODEL_ONLY"
               and result["status"] == result["latency"]["status"] == "conditional"
               and result["hardware_time_status"] == "UNKNOWN", "unexpected conditional timing replay")
        print("PASS conditional Lean timing replay, hardware bounds remain UNKNOWN", flush=True)
        if desktop:
            check_windows_paths(sdk, work, env)
            invoke("pwsh", "-NoProfile", "-File", sdk / "scripts/check-studio.ps1",
                   "-Exe", tools / "SSStudio.exe", "-NativeOnly")
            print("PASS WebView2 native self-test", flush=True)
        if extension:
            invoke("pwsh", "-NoProfile", "-File", sdk / "scripts/check-vscode.ps1")
            print("PASS isolated VS Code install and host checks", flush=True)
        print("PASS portable Windows SDK", info["git"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", default=kit.DEST, type=Path)
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--vscode", action="store_true")
    parser.add_argument("--records-only", action="store_true", help="skip Windows binaries and compiler checks")
    parser.add_argument("--local-preview", action="store_true",
                        help="check current engineering sources and evidence. No historical Alpha approval")
    args = parser.parse_args()
    if args.records_only and (args.desktop or args.vscode):
        parser.error("--records-only cannot run desktop or VS Code checks")
    smoke(args.archive.resolve(), args.desktop, args.vscode, args.records_only, local_preview=args.local_preview)
