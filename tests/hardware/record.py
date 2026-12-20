"""Archive positive lab evidence, omitting serial numbers and local paths."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil

ROOT = Path(__file__).resolve().parents[2]


def record(name, observation="observe"):
    bench = ROOT / "target/bench"
    flashed = json.loads((bench / f"{name}-flash.json").read_bytes())
    observed = json.loads((bench / f"{name}-{observation}.json").read_bytes())
    for key in ("elf", "probe", "model", "board", "idcode", "cpuid", "flash_kib_observed"):
        if flashed[key] != observed[key]:
            raise ValueError(f"inconsistent {key}")
    if not flashed["verified"] or flashed["write_protection"] or flashed["rdp"] != "aa":
        raise ValueError("invalid Flash verification")
    if not observed["matched_elf"] or observed["result"] != "PASS":
        raise ValueError("unverified observation")
    project = ROOT / ("target/assurance/targets" if observation == "delta" else "target/boards") / name
    build = project / ".ss" / "build"
    mode = json.loads((build / "image.json").read_bytes())["mode"]
    protected = mode == "Protected"
    if flashed.get("mode") != mode or flashed.get("artifact") != "PASS":
        raise ValueError("inconsistent artifact evidence")
    if protected and (not flashed["lean_theorems"] or observed.get("mode") != mode
                      or observed["status"] != flashed["status"] or flashed["status"] != "PROTECTED"):
        raise ValueError("missing Protected evidence")
    elf = (build / "firmware.elf").read_bytes()
    if hashlib.sha256(elf).hexdigest() != flashed["elf"]:
        raise ValueError("ELF no longer available")
    capture = bench / "artifacts" / name / flashed["elf"][:16]
    capture.mkdir(parents=True, exist_ok=True)
    for p in ("firmware.elf", "firmware.bin", "firmware.hex", "firmware.map", "image.json",
              "resolved.json", "toolchain.json", "report.json", "evidence.json", "commands.json"):
        shutil.copyfile(build / p, capture / p)
    for sub in build.glob("app_*"):
        if sub.is_dir() and sub.name[4:].isnumeric() and (sub / "app.elf").is_file():
            (capture / sub.name).mkdir(exist_ok=True)
            for part in ("app.elf", "app.bin", "app.map"):
                shutil.copyfile(sub / part, capture / sub.name / part)
    if protected or flashed.get("lean_theorems"):
        for p in ("lean.log", "Evidence.lean", "proof.json"):
            shutil.copyfile(build / p, capture / p)
    for p in project.iterdir():
        if p.is_file() and not p.name.startswith("."):
            shutil.copyfile(p, capture / p.name)
    for payload in (flashed, observed):
        del payload["probe"]
    report = {"hardware": True, "program": flashed, "observation": observed}
    filename = name if observation == "observe" else f"{name}-{observation}"
    path = ROOT / "tests/hardware/results" / f"{filename}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("name")
    p.add_argument("--observation", default="observe")
    args = p.parse_args()
    if any(not s.replace("-", "").replace("_", "").isalnum() for s in (args.name, args.observation)):
        raise SystemExit("invalid capture name")
    record(args.name, args.observation)
