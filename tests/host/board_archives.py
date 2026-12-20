"""Offline regression controls for the two original, locally built example ZIPs."""
import argparse
import json
from pathlib import Path
import runpy
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import release

checks = runpy.run_path(str(ROOT / "scripts/check-boards.py"))


def reject(call):
    try:
        call()
    except (AssertionError, ValueError):
        return
    raise AssertionError("mismatched pack accepted")


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def expect_mismatch(files, mode, changes):
    # Refresh the ordinary byte list. The structural and SDK checks must still reject.
    replaced = files | changes
    replaced["sha256.json"] = encode({k: release.digest(v) for k, v in replaced.items() if k != "sha256.json"})
    reject(lambda: checks["check_files"](replaced, mode))


def run(parent, kind):
    mode, count, matched = ("Standard", 9, 9) if kind == "standard" else ("Protected", 6, 6)
    name = checks[kind]["NAME"]
    archive = parent / (name + ".zip")
    files = checks["read_pack"](archive, name)
    if checks["check_files"](files, mode) != (count, matched):
        raise AssertionError("missing examples or historical matches")
    key = "STM32F407VET6/" + ("services" if kind == "standard" else "records")
    folder = key + "/prebuilt/"
    manifest = folder + "image.json"
    im = json.loads(files[manifest])
    elf = folder + "firmware.elf"
    controls = [
        {key + "/system.toml": files[key + "/system.toml"] + b"\n"},
        {key + "/hardware.toml": files[key.replace("F407VE", "G474RC") + "/hardware.toml"]},
        {key + "/unused.c": b""},
        {"README.md": files["README.md"] + b"other"},
        {folder + "report.md": files[folder + "report.md"].replace(b"RAM ", b"RAMX ")},
        {folder + "firmware.bin": files[folder + "firmware.bin"][:-4]},
        {folder + "firmware.hex": files[folder + "firmware.hex"][:-4]},
        {elf: files[elf][:-4]},
        {manifest: encode(im | {"simulation": True})},
        {manifest: encode(im | {"mode": "Standard" if mode == "Protected" else "Protected"})},
        {manifest: encode(im | {"cpu": "cortex-m7"})},
        {manifest: encode(im | {"configuration_sha256": "0" * 64})},
        {manifest: encode(im | {"flash": im["flash"] | {"programmed_bytes": 1}})},
        {manifest: encode(im | {"ram": im["ram"] | {"loaded_or_reserved": 1}})},
    ]
    if mode == "Standard":
        little = "STM32F407VET6/minimal/"
        info = little + "prebuilt/image.json"
        controls.extend([{little + "blink.c": files[little + "blink.c"] + b" "},
                         {info: encode(json.loads(files[info]) | {"configuration_sha256": "0" * 64})}])
    if mode == "Protected":
        meta = json.loads(files["results.json"])
        for change in ({"reference": None}, {"qemu": "RESULT 0 FAULTS 0"}, {"theorems": 0},
                       {"simulation_elf": im["elf_sha256"]}, {"simulation_theorems": True}):
            data = meta["projects"] | {key: meta["projects"][key] | change}
            controls.append({"results.json": encode(meta | {"projects": data}),
                             "README.md": checks[kind]["readme"](data).encode()})
    for changes in controls:
        expect_mismatch(files, mode, changes)
    reject(lambda: checks["check_files"](files | {"sha256.json": b"{}"}, mode))
    with tempfile.TemporaryDirectory(prefix="ss-archive-test-") as tmp:
        parent = Path(tmp).resolve()
        copy = parent / archive.name
        copy.write_bytes(archive.read_bytes())
        checksum = copy.with_suffix(".zip.sha256")
        checksum.write_text("0" * 64 + "  " + copy.name, encoding="ascii")
        reject(lambda: checks["read_pack"](copy, name))
        checksum.write_bytes(archive.with_suffix(".zip.sha256").read_bytes())
        checks["verify"](copy, unpack=parent)
        if any((parent / name / k).read_bytes() != v for k, v in files.items()):
            raise AssertionError("wrong unpacked bytes")
        try:
            checks["verify"](copy, unpack=parent)
        except FileExistsError:
            pass
        else:
            raise AssertionError("overwrote existing extraction")
    print(f"PASS {mode} {len(controls)+3} rejection controls including existing output")


if __name__ == "__main__":
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument("--dir", type=Path, default=ROOT / "dist")
    opts.add_argument("--only", choices=("standard", "protected"))
    args = opts.parse_args()
    for kind in ([args.only] if args.only else ("standard", "protected")):
        run(args.dir, kind)
