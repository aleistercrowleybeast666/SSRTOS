"""Rebuild, verify, and relate board artifacts to observations without using a probe."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

import replay
from replay import accept, prepare, require

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = Path(__file__).resolve().parent / "validation" / "firmware.json"
SCHEMA = "ssrtos-board-builds-v1"


def identity(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def reference():
    records = replay.review()
    replay.check_supplements(records, replay.CHECKPOINTS)
    replay.check_ledger()
    profiles = ("core", "dma", "fdcan", *(c for c in accept.CASES if c != "endurance"))
    required = {f"{board}-{case}" for board in accept.BOARDS for case in profiles
                if not (case == "fdcan" and board == "f407ve")}
    require(set(keys(records)) == required, "unaccounted P0 profile")
    return records


def keys(records):
    return sorted({key for (_, key) in records}, key=lambda s: (s.split("-", 1)[1], s))


def command(path, action):
    p = subprocess.run([accept.tool("ss"), action, path, "--json"], capture_output=True, timeout=900)
    if p.returncode:
        raise ValueError(f"{path.name} {action} failed " + (p.stdout + p.stderr).decode("utf8", "replace")[-900:])
    reply = json.loads(p.stdout)
    require(reply["ok"] is True and reply["data"]["verification"]["status"] == "PASS",
            f"{path.name} {action} missing artifact check")
    return reply["data"]


def inspect(project):
    output = project / ".ss/build"
    verified = command(project, "verify")
    image = replay.read(output / "image.json")
    manifest = replay.read(output / "evidence.json")
    elf = sha256((output / "firmware.elf").read_bytes()).hexdigest()
    require(elf == image["elf_sha256"] == verified["elf_sha256"] and image["simulation"] is False
            and manifest["simulation"] is False and image["outcome"] == "IMAGE_CONSISTENT", "wrong ELF")
    source = dict(inputs=identity(manifest["inputs"]), toolchain=manifest["toolchain"],
                  kernel=manifest["kernel"], commands=manifest["command_digest"])
    size = dict(flash=image["flash"]["programmed_bytes"], ram=image["ram"]["loaded_or_reserved"],
                timer=image["time_enforcement"], cache=image["cache"])
    row = dict(config=image["configuration_sha256"], mode=image["mode"], elf=elf,
               source=source, image=size, project=manifest["inputs"]["project"])
    return row, manifest["inputs"]["sdk"]


def applies(row, sample):
    """Exact binary, profile, toolchain, measured layout and target case required.
    An older execution remains an older execution even when all bytes agree."""
    p = sample["program"]
    return (sample["observation"]["result"] == "PASS" and p["verified"] is True
            and all(row[k] == p[k] for k in ("mode", "elf", "config"))
            and row["source"]["toolchain"] == sample["source"]["toolchain"]
            and row["image"] == sample["image"])


def classify(data, records):
    """Never absorb a FAIL into a PASS or assign another board's evidence."""
    result = {}
    for key, row in data["runs"].items():
        failures = [(r["program"]["observed_utc"], label) for (label, k), r in records.items()
                    if k == key and r["observation"]["result"] == "FAIL"
                    and all(row[a] == r["program"][a] for a in ("elf", "config", "mode"))]
        if failures:
            result[key] = ("FAIL", max(failures)[1])
            continue
        matches = [(r["program"]["observed_utc"], label, r) for (label, k), r in records.items()
                   if k == key and applies(row, r)]
        if not matches:
            result[key] = ("UNKNOWN", None)
            continue
        _, label, sample = max(matches)
        exact = row["source"] == sample["source"]
        result[key] = ("same_inputs" if exact else "same_artifact", label)
    return result


def file_map(home, files, label):
    require(files and isinstance(files, dict), "missing " + label)
    for name, old in files.items():
        item = (home / name).resolve(strict=True)
        require(item.is_relative_to(home) and item.is_file() and not Path(name).is_absolute()
                and ".." not in Path(name).parts and replay.digest(old), "invalid file in " + label)
        require(sha256(item.read_bytes()).hexdigest() == old, "changed " + label + " input " + name)


def check(data, records, complete=True):
    file_map(ROOT, data["sdk"], "sdk")
    return check_records(data, records, complete)


def check_records(data, records, complete=True):
    """Replay projects and measurements after the caller authenticates the SDK."""
    require(data["schema"] == SCHEMA and re.fullmatch("[0-9a-f]{40}", data["revision"]),
            "expected full Git source revision")
    require(set(data["runs"]) <= set(keys(records)) and data["runs"], "unknown or missing cases")
    if complete:
        require(set(data["runs"]) == set(keys(records)), "incomplete board list")
    for key, row in data["runs"].items():
        board, case = key.split("-", 1)
        hw, system = replay.plan(board, case)
        with tempfile.TemporaryDirectory(prefix="ss-rebuild-") as d:
            fixture = prepare.prepare(board, case, Path(d).resolve())
            file_map(fixture, row["project"], key)
        inputs = identity(dict(sdk=data["sdk"], project=row["project"]))
        require(inputs == row["source"]["inputs"] and system["mode"] == row["mode"]
                and replay.digest(row["config"]) and replay.digest(row["elf"]), "invalid " + key)
        candidates = [r for (_, k), r in records.items() if k == key and applies(row, r)]
        for match in candidates:
            replay.check_image(match["program"], row, hw, system)
    return classify(data, records)


def rebuild(root, selected, revision, existing=False):
    data = dict(schema=SCHEMA, revision=revision, runs={})
    for key in selected:
        board, case = key.split("-", 1)
        print("VERIFY" if existing else "BUILD", key, flush=True)
        if not existing:
            require(not (root / key).exists(), "use a new directory or --existing")
            prepare.prepare(board, case, root)
        project = accept.fixture(board, case, root)
        if not existing:
            command(project, "build")
        row, sdk = inspect(project)
        require(data.setdefault("sdk", sdk) == sdk, "SDK changed between builds")
        data["runs"][key] = row
        print("VERIFIED", key, row["elf"][:12], row["image"]["flash"], row["image"]["ram"], flush=True)
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--file", type=Path, default=DEFAULT, help="saved summary to compare or check")
    ap.add_argument("--output", type=Path, help="write fresh evidence to a new file")
    ap.add_argument("--revision", help="full Git revision of the SDK being rebuilt")
    modes = ap.add_mutually_exclusive_group()
    modes.add_argument("--build", type=Path, help="create fixtures in a new directory and verify")
    modes.add_argument("--existing", type=Path, help="verify already built fixtures")
    ap.add_argument("--case", action="append", default=[], help="specific board-case for local comparison")
    args = ap.parse_args()
    records = reference()
    all_keys = keys(records)
    require(set(args.case) <= set(all_keys), "unrecognized board-case")
    if args.build or args.existing:
        path = (args.build or args.existing).resolve()
        expected = None if args.output else replay.read(args.file)
        revision = args.revision if args.output else expected["revision"]
        require(revision and re.fullmatch("[0-9a-f]{40}", revision), "pass --revision <40 hex digits>")
        data = rebuild(path, args.case or all_keys, revision, bool(args.existing))
        result = check(data, records, complete=not args.case)
        if args.output:
            with args.output.open("x", encoding="utf8", newline="\n") as dest:
                json.dump(data, dest, sort_keys=True, indent=2)
                dest.write("\n")
        else:
            require(data["sdk"] == expected["sdk"], "SDK inputs changed")
            for key, row in data["runs"].items():
                old = expected["runs"][key]
                require(row == old, f"rebuild mismatch ({key})")
    else:
        require(not args.output and not args.case and not args.revision, "--build or --existing required")
        data = replay.read(args.file)
        result = check(data, records)
    for key, (kind, _) in result.items():
        if kind in ("UNKNOWN", "FAIL"):
            print(kind, key)
    print("PASS input/record checks", len(result), dict(Counter(v[0] for v in result.values())),
          "no hardware access")
    if any(v[0] == "FAIL" for v in result.values()):
        raise SystemExit("matching hardware failure")


if __name__ == "__main__":
    main()
