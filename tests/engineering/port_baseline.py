"""Compile matched reference inputs, verify ARM artifacts and compare resource and API changes offline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
BASE = HERE / "port-baseline.json"
FIXED = "87d0dd56202425eb6f620cdd96fb83f4dc747933"
CASES = {"minimal": "examples/minimal", "protected": "examples/protected_records",
         "f103": "tests/hardware/f103", "bxcan": "tests/hardware/stand",
         "g474": "tests/hardware/g474", "h743": "tests/hardware/h743",
         "stepped": "examples/stepped_io", "storage": "examples/dual_storage"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project(path, key):
    src = ROOT / CASES[key]
    path.mkdir()
    if key == "bxcan":
        shutil.copyfile(src / "bxcan.c", path / "bxcan.c")
        shutil.copyfile(src / "bxcan.toml", path / "system.toml")
        body = (ROOT / "examples/minimal/hardware.toml").read_text("utf8")
        (path / "hardware.toml").write_text(body + "\n" + (src / "bxcan.hw.toml").read_text("utf8"),
                                            "utf8", newline="\n")
    else:
        for p in src.iterdir():
            if p.is_file() and p.suffix in (".toml", ".rs", ".c", ".h"):
                shutil.copyfile(p, path / p.name)


def cli(exe, command, path):
    result = subprocess.run([exe, command, path, "--json"], cwd=ROOT, capture_output=True,
                            env=dict(os.environ, SSRTOS_SDK=str(ROOT)), timeout=480)
    if not result.stdout:
        raise RuntimeError(result.stderr.decode("utf8", "replace")[:300])
    answer = json.loads(result.stdout)
    if result.returncode or not answer["ok"]:
        raise RuntimeError((path.name, command, answer.get("message", "")[:550]))
    return answer["data"]


def compile_one(exe, work, key):
    path = work / key
    project(path, key)
    inputs = {p.name: sha(p) for p in sorted(path.iterdir())}
    built = cli(exe, "build", path)
    check = cli(exe, "verify", path)
    elf = path / ".ss/build/firmware.elf"
    if (check["verification"]["status"] != "PASS" or check["verification"]["scope"] != "artifact"
            or check["elf_sha256"] != sha(elf) or built["image"] != "IMAGE_CONSISTENT"):
        raise ValueError("artifact mismatch " + key)
    result = dict(inputs=inputs, flash=built["flash_programmed"], ram=built["ram_reserved"],
                  mode=built["mode"], mcu=json.loads((elf.parent / "resolved.json").read_bytes())["hardware"]["mcu"],
                  binary=check["bin_sha256"], elf=sha(elf))
    print("PASS", key, result["flash"], result["ram"], flush=True)
    return result


def names():
    headers = sorted((ROOT / "sdk/c/include").glob("*.h"))
    api = sorted(set(re.findall(r"\bss_driver_[a-zA-Z0-9_]+(?=\s*\()",
                                "\n".join(p.read_text("utf8") for p in headers))))
    return dict(c_api=api, files={p.relative_to(ROOT).as_posix(): sha(p)
                                 for p in headers + sorted((ROOT / "sdk/rust/src").rglob("*.rs"))})


def source_map():
    return {p.relative_to(ROOT).as_posix(): sha(p)
            for folder in ("kernel/src", "comm/src", "core/src", "arch/arm", "proof",
                           "driver/src", "platform/stm32/src", "platform/database")
            for p in sorted((ROOT / folder).rglob("*")) if p.is_file() and ".lake" not in p.parts
            and p.suffix in (".rs", ".S", ".lean", ".toml", ".in")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / ("target/debug/ss.exe" if os.name == "nt" else "target/debug/ss"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=2)
    args = parser.parse_args()
    base = args.out.resolve() == BASE
    if args.out.exists():
        parser.error("new output path required")
    git = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if base and git != FIXED:
        raise ValueError("frozen baseline must not be replaced")
    exe = args.cli.resolve()
    data = dict(revision=git, cli=sha(exe), sdk=source_map(), public=names(), scope="ARM build and verify only",
                rustc=subprocess.check_output(["rustc", "-Vv"], text=True).strip(),
                gcc=subprocess.check_output(["arm-none-eabi-gcc", "-dumpfullversion"], text=True).strip(),
                hardware_timing={"source": "tests/alpha/results/pll.json", "new_hardware": "UNKNOWN",
                                 "sha256": sha(ROOT / "tests/alpha/results/pll.json")})
    with tempfile.TemporaryDirectory(prefix="ss-ports-") as work, ThreadPoolExecutor(args.jobs) as pool:
        data["images"] = dict(zip(CASES, pool.map(lambda k: compile_one(exe, Path(work), k), CASES)))
    if not base:
        before = json.loads(BASE.read_bytes())
        if any(data[k] != before[k] for k in ("rustc", "gcc", "hardware_timing")):
            raise ValueError("toolchain or historical results differ")
        changes = {}
        for key, now in data["images"].items():
            old = before["images"][key]
            if any(old[k] != now[k] for k in ("inputs", "mcu", "mode")):
                raise ValueError("input drift " + key)
            changes[key] = dict(flash=now["flash"] - old["flash"], ram=now["ram"] - old["ram"],
                                binary_equal=now["binary"] == old["binary"])
        data["delta"] = changes
        data["added"] = sorted(set(data["public"]["c_api"]) - set(before["public"]["c_api"]))
        if set(before["public"]["c_api"]) - set(data["public"]["c_api"]):
            raise ValueError("removed public C API")
        data["changed"] = sorted(k for k in data["sdk"].keys() | before["sdk"].keys()
                                 if data["sdk"].get(k) != before["sdk"].get(k))
        if any(k.startswith(("kernel/src/", "comm/src/", "proof/")) for k in data["changed"]):
            raise ValueError("frozen inputs changed")
    with args.out.open("x", encoding="utf8", newline="\n") as output:
        json.dump(data, output, sort_keys=True, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
