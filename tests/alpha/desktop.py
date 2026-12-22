"""Check relocated Windows front ends from an immutable preflight kit. No board access."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import alpha_support as c
from alpha_support import require

sys.path.insert(0, str(c.ROOT / "scripts"))
import alpha_rights
import release

SMOKE = runpy.run_path(str(c.ROOT / "scripts/check-release.py"))
PREVIEW = "227015c422850f01bbde232b422719ac05d166c6"
DATA = c.RECORDS / "desktop.json"


def capture(archive):
    with tempfile.TemporaryDirectory(prefix="独立安装 ") as folder:
        work = Path(folder)
        sdk = work / "SSRTOS SDK"
        info = release.verify(archive.resolve(), unpack=sdk)
        require(info["git"] == PREVIEW, "unexpected preflight revision")
        alpha_rights.check_payload(c.read(alpha_rights.RECORD), set(info["files"]), lambda n: (sdk / n).read_bytes())
        tools = sdk / "dist"
        env = SMOKE["environment"](tools)

        def invoke(*args):
            proc = subprocess.run(args, cwd=work, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=480)
            if proc.returncode:
                raise RuntimeError((proc.stdout + proc.stderr).decode("utf8", "replace")[-1500:])
            return proc.stdout.decode("utf-8-sig")

        def cli(*args):
            return json.loads(invoke(tools / "ss.exe", *args, "--json"))["data"]

        invoke(sys.executable, sdk / "scripts/release.py", "--check-installed")
        api = invoke(sys.executable, sdk / "tools/vscode/sdk_docs.py", "--check", "--vsix", tools / release.VSIX)
        require(Path(cli("doctor")["sdk"]).samefile(sdk), "external SDK")
        n = SMOKE["check_catalog"](sdk, cli("catalog"))
        SMOKE["check_windows_paths"](sdk, work, env)
        print("PASS relocated manifest, doctor, PATH, catalog", n, flush=True)
        a = invoke("pwsh", "-NoProfile", "-File", sdk / "scripts/check-studio.ps1",
                   "-Exe", tools / "SSStudio.exe", "-NativeOnly")
        loc = Path(re.search(r"(?m)^Capture directory (.+)$", a)[1].strip())
        native = json.loads((loc / "native-check.json").read_text("utf-8-sig"))
        require(Path(native["cli"]).samefile(tools / "ss.exe"), "native CLI escaped the kit")
        print("PASS", native["checked"], flush=True)
        b = invoke("pwsh", "-NoProfile", "-File", sdk / "scripts/check-vscode.ps1")
        loc = Path(re.search(r"(?m)^VS Code isolated test (.+)$", b)[1].strip())
        host = c.read(loc / "host-pass.json")
        require(Path(host["installed"]).resolve().is_relative_to((loc / "installed").resolve()),
                "extension installed outside test directory")
        checks = [s for s in b.splitlines() if s.startswith("PASS ")]
        require(all(":\\" not in s and ":/" not in s for s in checks), "private path in log")
        print("PASS VS Code", host["version"], host["commands"], checks, flush=True)
        invoke(sys.executable, sdk / "scripts/release.py", "--check-installed")
        return dict(git=info["git"], preflight=c.digest(archive), sdk=c.identity(c.lineage.current()),
                    assets={k: info["files"][k] for k in release.DISTRIBUTION},
                    installed_files=len(info["files"]), templates=n,
                    native={k: native[k] for k in ("ok", "version", "checked")},
                    extension={k: host[k] for k in ("version", "commands", "checks")},
                    output=api.strip().splitlines() + checks, observed=c.now(), hardware="N/A")


def check(r, *, fresh=False):
    sdk = c.lineage.current() if fresh else c.lineage.campaign()
    require(r["git"] == PREVIEW and c.replay.digest(r["preflight"]) and r["sdk"] == c.identity(sdk)
            and r["assets"].keys() == release.DISTRIBUTION
            and all(v["bytes"] > 0 and c.replay.digest(v["sha256"]) for v in r["assets"].values())
            and r["installed_files"] > 1500 and r["hardware"] == "N/A"
            and r["templates"] == len(list((c.ROOT / "examples").glob("*/system.toml"))), "unreviewed SDK")
    native, ext = r["native"], r["extension"]
    require(native["ok"] is True and len(set(native["checked"])) == 15
            and set(native["checked"]) >= {"build", "source-edit", "verify", "load", "language", "light-dark"}
            and ext["commands"] == 23 and ext["checks"] == "passed"
            and any("restricted mode" in s for s in r["output"])
            and any("242 documented" in s for s in r["output"]), "editor scope")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    require(not args.save or args.preflight, "fresh preflight kit required")
    row = capture(args.preflight) if args.preflight else c.read(DATA)
    check(row, fresh=bool(args.preflight))
    if args.save:
        c.write_new(DATA, row)
    print("PASS local preflight kit", row["git"], row["templates"], "templates")
