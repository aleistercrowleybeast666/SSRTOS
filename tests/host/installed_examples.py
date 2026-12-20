"""Replay an end user's three ZIP workflow (Windows x64). Never opens a probe."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import release

kit = runpy.run_path(str(ROOT / "scripts/check-release.py"))
packs = runpy.run_path(str(ROOT / "scripts/check-boards.py"))
ensure = kit["ensure"]
SAMPLE = ("STM32H743ZIT6/pipeline", "STM32G474RCT6/services", "STM32F407VET6/records")


def invoke(env, cwd, *args, fail=False):
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=480, stdin=subprocess.DEVNULL)
    if (result.returncode != 0) != fail:
        raise RuntimeError((result.stdout + result.stderr).decode("utf-8", "replace")[-1500:])
    return result.stdout


def snapshot(folder):
    return {p.relative_to(folder): release.digest(p.read_bytes())
            for p in folder.rglob("*") if p.is_file() and ".ss" not in p.relative_to(folder).parts}


def changed_input(cli, project):
    # This routine is only called on a fresh extraction in TemporaryDirectory.
    source = project / "source.c"
    original = source.read_bytes()
    ensure(original.count(b"+ 307u") == 1, "wrong demo source")
    try:
        source.write_bytes(original.replace(b"+ 307u", b"+ 308u"))
        delta = cli("impact", ".")
        ensure(delta["kind"] == "pre_build_estimate" and delta["baseline_intact"]
               and delta["direct"] == ["source"] and not delta["evidence_reused"]
               and sorted(delta["interface_affected"]) == ["filter", "observer"]
               and not delta["resource_time_affected"]
               and delta["mandatory_checks"], f"source change not tracked {delta['direct']}")
        print("PASS pipeline direct", delta["direct"], "interface", delta["interface_affected"],
              "time/resource", delta["resource_time_affected"], flush=True)
        for opts in ([], ["--simulation"]):
            cli("verify", ".", *opts, code="SS454")
        ensure(not cli("analyze", ".")["image_current"], "stale image shown as current")
    finally:
        source.write_bytes(original)
    ensure(cli("analyze", ".")["image_current"], "original image lost")
    print("PASS changed C source, stale target and simulation both SS454, restored private copy", flush=True)


def exercise(project, env, tools, sdk):
    def cli(*args, code=None):
        result = json.loads(invoke(env, project, tools / "ss.exe", *args, "--json", fail=bool(code)))
        if code:
            ensure(not result["ok"] and result["code"] == code, str(result))
            return None
        ensure(result["ok"], str(result))
        return result["data"]

    before = snapshot(project)
    ensure(Path(cli("doctor")["sdk"]).samefile(sdk), "wrong SDK")
    original = json.loads((project / "prebuilt/image.json").read_bytes())
    mode = original["mode"]
    print("Replaying", project.parent.name, project.name, mode, flush=True)
    for sim in (False, True):
        profile = "simulation" if sim else "build"
        result = cli("test" if sim else "build", ".")
        verify = cli("verify", ".", *(["--simulation"] if sim else []))
        linked = json.loads(invoke(env, project, tools / "ss-verify.exe", ".", profile))
        ensure(result["status"] == verify["status"] == mode.upper() and linked["mode"] == mode
               and linked["outcome"] == verify["image"] == result["image"] == "IMAGE_CONSISTENT"
               and verify["verification"]["status"] == "PASS"
               and verify["simulation"] == linked["simulation"] == sim
               and all(verify[k] == linked[k] for k in ("elf_sha256", "bin_sha256")), "verification drift")
        if mode == "Protected":
            ensure(result["lean_theorems"] == verify["lean_theorems"] > 0 and verify["impact"]["mandatory_checks"],
                   "missing required Protected checks")
        if sim:
            expected = {"minimal": "TICKS 3", "records": "RESULT 0 FAULTS 1"}.get(project.name, "RESULT 0 FAULTS 0")
            ensure(result["simulation"].splitlines()[-1] == expected, "wrong simulation result")
        else:
            ensure(linked == original, "rebuilt target differs from example image")
            for filename in packs["standard"]["ARTIFACTS"]:
                if filename != "report.md":
                    ensure((project / "prebuilt" / filename).read_bytes()
                           == (project / ".ss/build" / filename).read_bytes(), "prebuilt mismatch " + filename)
    if project.name == "pipeline" and project.parent.name == "STM32H743ZIT6":
        changed_input(cli, project)
    ensure(snapshot(project) == before, "project source or reference files modified")
    print("PASS", project.parent.name, project.name, "same target, expected simulation outcome, sources intact", flush=True)


def replay(parent, all_projects):
    with tempfile.TemporaryDirectory(prefix="ss-use-") as tmp:
        work = Path(tmp).resolve()
        sdk, projects = work / "便携 SDK", work / "我的 工程"
        projects.mkdir()
        archive = parent / release.DEST.name
        info = release.verify(archive, expected=release.checksum_for(archive), unpack=sdk)
        tools = sdk / "dist"
        env = kit["environment"](tools)
        paths = []
        for pack in (packs["standard"], packs["protected"]):
            folder = pack["NAME"]
            output = invoke(env, sdk, sys.executable, sdk / "scripts/check-boards.py",
                            parent / (folder + ".zip"), "--unpack", projects)
            print(output.decode("utf8").strip(), flush=True)
            paths.extend(p.parent for p in (projects / folder).glob("*/*/system.toml"))
        found = {p.parent.name + "/" + p.name: p for p in paths}
        ensure(len(found) == len(paths) == 15, "wrong set of unpacked examples")
        for key in sorted(found) if all_projects else SAMPLE:
            exercise(found[key], env, tools, sdk)
        print("PASS three ZIPs", info["git"], len(found) if all_projects else len(SAMPLE),
              "fresh example builds and proxy simulations, no hardware access")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dir", type=Path, default=ROOT / "dist", help="three original ZIPs and SHA-256 files")
    cli.add_argument("--all", action="store_true", help="exercise all 15 projects instead of a three-project sample")
    args = cli.parse_args()
    replay(args.dir.resolve(), args.all)
