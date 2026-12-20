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
        output = invoke("python", sdk/"scripts/check-review.py", "--all-services", limit=1800)
        print(output.decode("utf-8", "replace").strip(), flush=True)
        protected = work / "Protected"
        cli("new", protected, "protected_memory")
        cli("build", protected)
        cli("verify", protected)
        p = work / "Timing"
        cli("new", p, "realtime")
        for flags in ([], ["--check"]):
            cli("realtime", p, "--strict", "--require-latency", *flags)
        print("PASS dry runs, Protected build and verification, Lean proof and evidence replay", flush=True)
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
