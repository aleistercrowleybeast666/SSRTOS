"""One-time legacy archive. Use tests/acceptance/bench.py for new runs."""
from pathlib import Path
import argparse
import hashlib
import json
import re

ROOT = Path(__file__).resolve().parents[2]


def destination(name, observation):
    for part in (name, observation):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", part):
            raise ValueError("invalid archive component")
    stem = name if observation == "observe" else f"{name}-{observation}"
    if re.fullmatch("con|prn|aux|nul|com[0-9]|lpt[0-9]", stem, re.I):
        raise ValueError("reserved archive name")
    path = ROOT / "tests/hardware/results" / f"{stem}.json"
    if (path.resolve() != path or path.exists() or path.is_symlink()
            or path.parent.exists() and not path.parent.is_dir()):
        raise ValueError(f"reserved or archived {stem}. Use tests/acceptance/bench.py with a fresh --run-id")
    return path


def public(value, probe):
    """Project a runner result without serials, paths or diagnostic text."""
    if isinstance(value, dict):
        omit = {"probe", "probe_id", "probe_serial", "serial", "serial_number", "stderr", "stdout",
                "cwd", "path", "log", "directory", "private", "command_line"}
        return {key: public(item, probe) for key, item in value.items()
                if key.lower() not in omit and not key.lower().endswith(("_path", "_log", "_serial"))
                and public(key, probe) == key}
    if isinstance(value, list):
        return [public(item, probe) for item in value]
    if isinstance(value, str):
        serial = probe and probe.casefold() in value.casefold() and (
            len(probe) >= 6 or re.search(r"(?<![\w-])" + re.escape(probe) + r"(?![\w-])", value, re.I))
        if "\\" in value or ("/" in value and value != "N/A") or serial:
            return "[omitted]"
    return value


def paired(flashed, observed, mode, digest):
    for key in ("elf", "probe", "model", "board", "idcode", "cpuid", "flash_kib_observed"):
        if flashed[key] != observed[key]:
            raise ValueError(f"inconsistent {key}")
    if flashed["verified"] is not True or flashed["write_protection"] is not False or flashed["rdp"] != "aa":
        raise ValueError("invalid Flash verification")
    if observed["matched_elf"] is not True or observed["result"] != "PASS":
        raise ValueError("unverified observation")
    protected = mode == "Protected"
    if flashed.get("mode") != mode or flashed.get("artifact") != "PASS":
        raise ValueError("inconsistent artifact evidence")
    if protected and (not flashed["lean_theorems"] or observed.get("mode") != mode
                      or observed["status"] != flashed["status"] or flashed["status"] != "PROTECTED"):
        raise ValueError("missing Protected evidence")
    if flashed["elf"] != digest:
        raise ValueError("ELF no longer available")
    return public({"hardware": True, "program": flashed, "observation": observed}, flashed["probe"])


def check_capture(project, digest):
    """Existing copies must be identical before allowing another legacy write."""
    capture = ROOT / "target/bench/artifacts" / project.name / digest[:16]
    if capture.resolve() != capture or capture.exists() and not capture.is_dir():
        raise ValueError("redirected or unavailable legacy capture")
    if not capture.is_dir():
        return
    for saved in capture.rglob("*"):
        if saved.resolve() != saved:
            raise ValueError("redirected legacy capture")
        if saved.is_file():
            part = saved.relative_to(capture)
            source = project / ".ss/build" / part
            if not source.is_file():
                source = project / part
            if not source.is_file() or source.read_bytes() != saved.read_bytes():
                raise ValueError("legacy capture already in use. Use tests/acceptance/bench.py")


def preserve(source, target):
    if source.resolve() != source or target.resolve() != target:
        raise ValueError("redirected archive file")
    data = source.read_bytes()
    if target.is_file() and target.read_bytes() == data:
        return  # A later progress sample may refer to the same image.
    with target.open("xb") as output:
        output.write(data)


def record(name, observation="observe"):
    # Check the destination before reading private inputs or copying artifacts.
    path = destination(name, observation)
    bench = ROOT / "target/bench"
    flashed = json.loads((bench / f"{name}-flash.json").read_bytes())
    observed = json.loads((bench / f"{name}-{observation}.json").read_bytes())
    project = ROOT / ("target/assurance/targets" if observation == "delta" else "target/boards") / name
    build = project / ".ss" / "build"
    mode = json.loads((build / "image.json").read_bytes())["mode"]
    digest = hashlib.sha256((build / "firmware.elf").read_bytes()).hexdigest()
    report = paired(flashed, observed, mode, digest)
    check_capture(project, digest)
    protected = mode == "Protected"
    capture = bench / "artifacts" / name / flashed["elf"][:16]
    if capture.resolve() != capture:
        raise ValueError("redirected archive")
    capture.mkdir(parents=True, exist_ok=True)
    for p in ("firmware.elf", "firmware.bin", "firmware.hex", "firmware.map", "image.json",
              "resolved.json", "toolchain.json", "report.json", "evidence.json", "commands.json"):
        preserve(build / p, capture / p)
    for sub in build.glob("app_*"):
        if sub.is_dir() and sub.name[4:].isnumeric() and (sub / "app.elf").is_file():
            (capture / sub.name).mkdir(exist_ok=True)
            for part in ("app.elf", "app.bin", "app.map"):
                preserve(sub / part, capture / sub.name / part)
    if protected or flashed.get("lean_theorems"):
        for p in ("lean.log", "Evidence.lean", "proof.json"):
            preserve(build / p, capture / p)
    for p in project.iterdir():
        if p.is_file() and not p.name.startswith("."):
            preserve(p, capture / p.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("name")
    p.add_argument("--observation", default="observe")
    args = p.parse_args()
    try:
        record(args.name, args.observation)
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit("Archive stopped. " + str(error)) from None
