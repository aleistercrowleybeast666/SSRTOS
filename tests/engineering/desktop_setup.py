"""Exercise a disposable verified kit in a Unicode path without global installation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"scripts"))
import release as kit
import studio_setup as setup
from kit_layout import require


def run(*args, ok=True, env=None, cwd=None):
    result = subprocess.run(args, capture_output=True, timeout=360, env=env, cwd=cwd,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    require((result.returncode == 0) == ok, f"{Path(args[0]).name} returned {result.returncode}: " +
            result.stderr.decode('utf8', 'replace')[-420:])
    return result.stdout


def installed_ui(root, home, env):
    cache = home / "WebView"
    run(root/"dist/SSStudio.exe", "--self-test", cwd=root, env={**env, "SSRTOS_STUDIO_DATA": str(cache)})
    native = json.loads((cache/"native-check.json").read_bytes())
    project = Path(native["project"])
    require(native["ok"] and Path(native["cli"]) == root/"dist/ss.exe" and
            project.is_relative_to(cache) and (project/"ssrtos/driver/src/lib.rs").is_file() and
            (project/"ssrtos.lock").is_file(), "native self-test needs a private SDK copy")
    require({"build","verify","identify-plan","source-edit"}.issubset(native["checked"]), "incomplete GUI test")
    return dict(status="PASS", steps=native["checked"], runtime=native["version"], embedded=True)


def test(archive, dest, gui, existing=None):
    with tempfile.TemporaryDirectory(prefix="ss-fixture-") as temp:
        base = Path(temp)
        root = base/"中文路径 Studio"
        previous = base/"SDK portable"
        fixture = base/"Registration.exe"
        installer = base/"SSStudio Setup.exe"
        expected = kit.checksum_for(archive)
        if existing is None:
            result = setup.build(archive, installer, expected, (setup.SETUP/"RegistrationFixture.cs", fixture))
        else:
            installer = existing.resolve(strict=True)
            result = setup.check(installer,archive)
            require(result["archive"] == expected,"setup differs from specified portable ZIP")
        run(installer, "--verify-payload")
        original = kit.verify(archive, expected=expected, unpack=previous)
        cmd = (installer,"--quiet","--dir",root)
        run(*cmd)
        run(*cmd,ok=False)
        run(installer,"--audit","--dir",root)
        same = kit.check_installed(root)
        require(same == original, "installed manifest or SDK changed")
        if not existing:
            run(fixture,base/"测试 profile",root,previous)
        env=dict(os.environ)
        for key in ("SSRTOS_SDK","SSRTOS_CLI","SSRTOS_PROJECT_MODE","PYTHONPATH","NODE_PATH"):
            env.pop(key,None)
        env["SSRTOS_HOME"]=str(base/"SDK home")
        found=json.loads(run(root/"dist/ss.exe","catalog","--json",cwd=base,env=env))["data"]
        require(Path(found["sdk"]) == root and found["templates"], "local SDK or templates missing")
        native=installed_ui(root,base,env) if gui else {"status":"NOT_RUN"}
        extra={p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} - set(same["files"]) - {kit.MANIFEST}
        require(not extra, "SDK modified by host workflow: "+str(sorted(extra)[:3]))
        sentinel = root/"examples/minimal/keep-me.c"
        sentinel.write_bytes(b"/* user */\n")
        src=root/"driver/src/lib.rs"
        saved=src.read_bytes()
        src.write_bytes(saved+b"\n// private edit\n")
        run(installer,"--audit","--dir",root,ok=False)
        run(*cmd,"--remove",ok=False)
        require((root/"LICENSE").is_file() and src.read_bytes().endswith(b"// private edit\n"),
                "removal affected modified SDK")
        src.write_bytes(saved)
        run(*cmd,"--remove")
        require(sentinel.read_bytes()==b"/* user */\n" and not (root/"dist/SSStudio.exe").exists() and
                {f for f in root.rglob("*") if f.is_file()} == {sentinel}, "unexpected uninstall footprint")
        require((previous/"LICENSE").is_file(),"portable kit should be independent")
        data=dict(schema=1,scope="offline host, no connected devices",source=original["git"],installer=result,
                  templates=len(found["templates"]),registered_in_fixture="PASS" if not existing else "NOT_RUN",
                  cases=["Unicode path","spaces","no SDK environment","payload equality","occupied destination",
                         "audit","modified SDK stops removal","no host caches in SDK","added file retained","portable copy intact"],
                  WebView2=native,status="PASS")
        if dest:
            require(not dest.exists(),"choose a new result file")
            dest.write_text(json.dumps(data,indent=2,sort_keys=True)+"\n","utf8",newline="\n")
        print(json.dumps(data,sort_keys=True))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip",type=Path)
    parser.add_argument("--setup",type=Path)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--native",action="store_true")
    args=parser.parse_args()
    test(args.zip,args.out,args.native,args.setup)
