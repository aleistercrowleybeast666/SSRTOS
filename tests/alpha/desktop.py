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
CANDIDATE = "4d029bbebbdcacbe90641ec8c83ea907887b2af6"
ARCHIVE = "422c872938aa77567334aa310100f3d93696c5429d6fd2af0cdc0eaaf8522a1a"
CURRENT = c.RECORDS / "desktop33.json"


def capture(archive):
    with tempfile.TemporaryDirectory(prefix="独立安装 ") as folder:
        work = Path(folder)
        sdk = work / "SSRTOS SDK"
        info = release.verify(archive.resolve(), unpack=sdk)
        require(info["git"] == CANDIDATE and c.digest(archive) == ARCHIVE, "unexpected preflight revision")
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
    require(r["git"] == (CANDIDATE if fresh else PREVIEW)
            and (r["preflight"] == ARCHIVE if fresh else c.replay.digest(r["preflight"])) and r["sdk"] == c.identity(sdk)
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


def frontend(archive):
    """Replay the built web UI with the released CLI and the reviewed source tree."""
    import os
    import studio_storage as st
    kit = c.read(CURRENT)
    check(kit, fresh=True)
    require(c.digest(archive) == kit["preflight"], "unexpected CLI archive")
    with tempfile.TemporaryDirectory(prefix="预览版 ") as tmp:
        sdk = Path(tmp) / "SSRTOS SDK"
        release.verify(archive.resolve(), unpack=sdk)
        cli = sdk / "dist/ss.exe"
        env = dict(os.environ, SSRTOS_CLI=str(cli))
        lines = []
        bundle = c.digest(st.BUNDLE)
        require(bundle == kit["assets"][st.KEY]["sha256"], "build the reviewed editor first")
        for args in (["tests/host/review.cjs"], ["tests/host/studio.cjs"], ["tests/host/studio.cjs", "--storage"]):
            proc = subprocess.run(["node", *args], cwd=c.ROOT, env=env, capture_output=True, timeout=900)
            require(proc.returncode == 0, "failed " + " ".join(args))
            lines.extend(s for s in proc.stdout.decode("utf8").splitlines() if s.startswith("PASS "))
        require(c.digest(st.BUNDLE) == bundle, "changed editor during regression")
        return dict(kit=kit["preflight"], cli=c.digest(cli), frontend=lines, bundle=bundle,
                    sdk=c.identity(c.lineage.current()), observed=c.now())


def check_frontend(row, kit):
    import studio_storage as st
    tested = c.read(st.RECORD)
    st.check(tested)
    require(kit["preflight"] == row["kit"] == ARCHIVE and row["sdk"] == kit["sdk"]
            and row["cli"] == kit["assets"]["dist/ss.exe"]["sha256"]
            and row["bundle"] == kit["assets"][st.KEY]["sha256"] == tested["current"]["sha256"]
            and row["frontend"] == tested["frontend"]
            and c.replay.utc(row["observed"]) >= c.replay.utc(kit["observed"]), "editor or CLI recheck drift")
    print("PASS", len(row["frontend"]), "web editor cases with preflight CLI")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    jobs = parser.add_mutually_exclusive_group()
    jobs.add_argument("--preflight", type=Path)
    jobs.add_argument("--frontend", type=Path, help="preflight ZIP and separately built web editor")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    require(not args.save or args.preflight or args.frontend, "fresh preflight kit required")
    check(c.read(DATA))
    row = capture(args.preflight) if args.preflight else c.read(CURRENT)
    check(row, fresh=True)
    if args.save and args.preflight:
        c.write_new(CURRENT, row)
    if not args.preflight:
        record = c.RECORDS / "frontend34.json"
        web = frontend(args.frontend) if args.frontend else c.read(record)
        check_frontend(web, row)
        if args.save:
            c.write_new(record, web)
    print("PASS local preflight kit", row["git"], row["templates"], "templates")
