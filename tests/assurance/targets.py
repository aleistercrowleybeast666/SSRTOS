"""Rebuild only the four assurance fixtures. Never opens a probe or flashes a board."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import json
import os
import shutil
import sys
import tomllib
from common import ROOT, LOCAL, fingerprints, require, run, save, sha

sys.path.insert(0, str(ROOT / "tests/hardware"))
sys.path.insert(0, str(ROOT / "tests/host"))
import guard_profiles
import prepare
from editor import run as cli

BOARDS = ("f407ve", "g474rc", "h743zi", "f103c8")
WORK = LOCAL / "targets"
PIN = tomllib.loads((ROOT / "tools/profiles/protected-v1.toml").read_text(encoding="utf-8"))


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def read(path):
    return json.loads(path.read_bytes())


def label(board, sim):
    if board == "f103c8":
        return "f103c8-" + ("cpu" if sim else "uart")
    return board + "-lifecycle"


def setup(board, sim, build):
    target = WORK / label(board, sim)
    if build:
        if board == "f103c8":
            source = ROOT / "tests" / ("simulation" if sim else "hardware") / "f103"
            shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".ss"))
        elif not sim:
            prepare.prepare(board, "lifecycle", WORK)
    require(target.resolve(strict=True) == target.absolute(), "invalid fixture path")
    return target


def artifact(board, sim, build):
    project = setup(board, sim, build)
    protected = board != "f103c8"
    flags = ["--protected-dev"] if protected else []
    if build:
        if protected:
            cli("build", project, error="SS403")
        elif not sim:
            profile = cli("port", "check", project)["profile"]
            require(not profile["mpu"] and not profile["protected_dev"], "unexpected F103 profile")
        cli("test" if sim else "build", project, *flags)
    verified = cli("verify", project, *flags, *(["--simulation"] if sim else []))
    folder = project / ".ss" / ("simulation" if sim else "protected-dev" if protected else "build")
    image = read(folder / "image.json")
    manifest = read(folder / "evidence.json")
    report = read(folder / "report.json")
    tools = read(folder / "toolchain.json")
    commands = read(folder / "commands.json")
    require(verified["image"] == image["outcome"] == "IMAGE_CONSISTENT"
            and not verified["hardware_verified"] and not verified["verified_protected"]
            and image["simulation"] == sim and image["cpu"] == ("cortex-m3" if not protected else
                "cortex-m7" if board == "h743zi" else "cortex-m4"), "mode or CPU mismatch")
    for ext in ("elf", "bin"):
        require(sha((folder / ("firmware." + ext)).read_bytes()) ==
                image[ext + "_sha256"] == verified[ext + "_sha256"], "firmware mismatch")
    if protected:
        guard_profiles.audit(project, board, "lifecycle", sim)
        require(tools["profile_sha256"] == sha((ROOT / "tools/profiles/protected-v1.toml").read_bytes())
                and tools["direct_rustc"] and not tools["third_party_firmware_extensions"]
                and not tools["environment_keys"] and not tools["project_cargo_configs"],
                "unexpected toolchain or external configuration")
        libs = tools["runtime_libraries"]
        for key in ("core", "compiler_builtins"):
            require(libs[key]["sha256"] == PIN["libraries"][key], "unexpected runtime")
        require(not any(report["lean"][flag] for flag in ("binary_semantics_proven",
                "hardware_time_proven", "implementation_refinement_proven", "schedulability_proven")),
                "excess proof claim")
    if sim:
        require(f"RESULT 0 FAULTS {int(protected)}" in report["simulation_log"], "unexpected CPU result")
    result = {
        "status": report["status"], "cpu": image["cpu"], "simulation": sim,
        "elf": image["elf_sha256"], "bin": image["bin_sha256"],
        "kernel_load": manifest["kernel"], "applications": manifest["images"],
        "configuration": image["configuration_sha256"],
        "inputs": manifest["inputs"]["project"], "sdk_inputs_digest": canonical(manifest["inputs"]["sdk"]),
        "compiler_invocations": dict(Counter(c[0] for c in commands)),
        "toolchain": manifest["toolchain"], "commands": manifest["command_digest"],
        "proof_sha256": manifest["files"].get("proof.json"),
        "model_theorems": verified["lean_theorems"], "officially_verified": False,
        "flash_programmed": image["flash"]["programmed_bytes"], "ram_loaded_reserved": image["ram"]["loaded_or_reserved"],
        "cpu_test_terminal": report["simulation_log"].strip().splitlines()[-1] if sim else None,
    }
    if protected and not sim:
        record = ROOT / "tests/hardware/results" / f"{board}-lifecycle-delta.json"
        measured = read(record)
        require(measured["program"]["verified"] and measured["observation"]["matched_elf"]
                and measured["observation"]["result"] == "PASS"
                and measured["observation"]["elf"] == measured["program"]["elf"], "missing board match")
        result["hardware_record"] = record.relative_to(ROOT).as_posix()
        result["observed_elf"] = measured["program"]["elf"]
        result["same_as_observed_elf"] = result["observed_elf"] == result["elf"]
    return result


def audit(board, build):
    rows = [artifact(board, sim, build) for sim in (False, True)]
    print("PASS", board, "ELF", rows[0]["elf"][:16], "board match", rows[0].get("same_as_observed_elf"),
          flush=True)
    return board, rows


def main(options):
    require(__debug__, "assertions required for existing profile checks")
    os.environ["SSRTOS_SDK"] = str(ROOT)
    WORK.mkdir(parents=True, exist_ok=True)
    require(1 <= options.jobs <= 3, "choose one to three local compiler jobs")
    with ThreadPoolExecutor(max_workers=options.jobs) as pool:
        rows = dict(pool.map(lambda b: audit(b, options.build), BOARDS))
    save("targets.json", {
        "fixtures": rows, "automatic_credit": False, "protected_release": False,
        "inputs": fingerprints(["tests/assurance/targets.py", "tests/hardware/prepare.py",
                                "tests/host/guard_profiles.py", "tools/profiles/protected-v1.toml",
                                *[v[0]["hardware_record"] for v in rows.values() if "hardware_record" in v[0]]]),
    }, options.check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="rebuild locally before re-verifying")
    parser.add_argument("--check", action="store_true", help="fail instead of refreshing the public result")
    parser.add_argument("--jobs", type=int, default=1)
    main(parser.parse_args())
