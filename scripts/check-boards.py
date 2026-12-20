"""Check example ZIPs against an SDK, offline. Never executes a packaged binary."""
import argparse
import json
from pathlib import Path
import re
import runpy
import struct
import sys
import tempfile
from zipfile import BadZipFile, ZipFile

import release
from kit_layout import public_data, require

protected = runpy.run_path(str(Path(__file__).with_name("build-protected.py")))
standard = protected["common"]
DEFAULT = release.ROOT / "dist"
SUFFIXES = (".c", ".rs", ".h", ".toml")
LIMIT = 32 * 1024 * 1024


def read_pack(archive, name):
    require(archive.is_file() and archive.stat().st_size <= LIMIT, "missing or oversized ZIP")
    digest = release.digest(archive.read_bytes())
    sidecar = archive.with_suffix(".zip.sha256").read_text(encoding="ascii")
    require(sidecar.split() == [digest, archive.name], "wrong ZIP checksum or archive name")
    with ZipFile(archive) as package:
        entries = package.infolist()
        require(0 < len(entries) <= 150 and sum(i.file_size for i in entries) <= LIMIT,
                "unexpected archive size")
        files = {}
        folded = set()
        for entry in entries:
            full = entry.filename
            release.validate_name(full)
            require(full.startswith(name + "/") and entry.external_attr >> 28 == 8
                    and full.casefold() not in folded, "unexpected entry " + full)
            folded.add(full.casefold())
            key = full[len(name) + 1:]
            data = package.read(entry)
            public_data(key, data)
            files[key] = data
    return files


def check_image(key, mode, files, work):
    model = key.split("/")[0]
    prefix = key + "/prebuilt/"
    image = json.loads(files[prefix + "image.json"])
    ram = image["ram"]["loaded_or_reserved"]
    report = files[prefix + "report.md"].decode("utf-8")
    require(image["mode"] == mode and image["outcome"] == "IMAGE_CONSISTENT"
            and image["simulation"] is False and image["flash"]["base"] == 0x08000000
            and image["cpu"] == ("cortex-m7" if model.startswith("STM32H7") else "cortex-m4")
            and f"**{mode.upper()}** · {model} · 目标固件" in report
            and f"|RAM 装载与预留|{ram}|" in report, key + " target or resource report mismatch")
    for ext in ("elf", "bin", "hex"):
        require(image[ext + "_sha256"] == release.digest(files[prefix + "firmware." + ext]),
                key + " invalid " + ext)
    folder = work / key / "prebuilt"
    folder.mkdir(parents=True)
    for item in standard["ARTIFACTS"]:
        (folder / item).write_bytes(files[prefix + item])
    standard["check_flash"](folder, image["flash"])
    return image


def check_pair(board, case, mode, project, files, work, baseline, results):
    model = standard["prepare"].BOARDS[board][0]
    key = f"{model}/{case}"
    names = {p.name: p.read_bytes() for p in project.iterdir() if p.is_file() and p.suffix in SUFFIXES}
    expected = {key + "/" + name for name in names}
    expected.update(key + "/prebuilt/" + name for name in standard["ARTIFACTS"])
    require({k for k in files if k.startswith(key + "/")} == expected and all(
        files[key + "/" + k] == v for k, v in names.items()), key + " unexpected files or source drift")
    image = check_image(key, mode, files, work)
    inputs = dict(project={k: release.digest(v) for k, v in names.items()},
                  config=image["configuration_sha256"], elf=image["elf_sha256"])
    reference = board + "-" + case
    require(reference in baseline["runs"]
            and all(baseline["runs"][reference][k] == v for k, v in inputs.items()),
            key + " source/configuration/ELF not at board baseline")
    if case == "minimal":
        ref = baseline["runs"][reference]
        require(ref["bin"] == image["bin_sha256"] and ref["flash"] == image["flash"]["programmed_bytes"]
                and ref["ram"] == image["ram"]["loaded_or_reserved"], key + " different heartbeat image")
    if mode == "Protected":
        row = results[key]
        require(all(row[k] == v for k, v in inputs.items()) and row["reference"] == reference
                and row["qemu"] == "RESULT 0 FAULTS " + str(protected["EXPECTED"][case])
                and row["flash"] == image["flash"]["programmed_bytes"]
                and row["ram"] == image["ram"]["loaded_or_reserved"]
                and re.fullmatch("[0-9a-f]{64}", row["simulation_elf"]) and row["simulation_elf"] != row["elf"]
                and type(row["theorems"]) is int and type(row["simulation_theorems"]) is int
                and row["theorems"] > 0 and row["simulation_theorems"] > 0,
                key + " results mismatch")
    return key, expected, reference, image


def references_for(mode):
    if mode == "Protected":
        return protected["reference_data"]()
    # Resolve only scripts in this SDK. Never import files from the example ZIP.
    folder = str(release.ROOT / "tests/acceptance")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import minimal_bench as heartbeat

    heartbeat.review(heartbeat.replay.read(heartbeat.SAVED))
    fixed = heartbeat.replay.read(heartbeat.INPUTS)
    baseline = json.loads(protected["BASELINE"].read_bytes())
    for board, ref in fixed["boards"].items():
        key = board + "-minimal"
        require(key not in baseline["runs"], "duplicate reference " + key)
        baseline["runs"][key] = ref
    return baseline


def check_files(files, mode):
    require(__debug__, "use Python without -O to enable flash layout assertions")
    require(mode in ("Standard", "Protected"), "unexpected package mode")
    sums = {k: release.digest(v) for k, v in files.items() if k != "sha256.json"}
    require(json.loads(files["sha256.json"]) == sums, "individual file checksum mismatch")
    baseline = references_for(mode)
    expected = {"README.md", "sha256.json"}
    results = {}
    if mode == "Protected":
        expected.add("results.json")
        index = json.loads(files["results.json"])
        require(index["mode"] == mode and index["version"] == release.VERSION and index["schema"] == 1
                and index["baseline_revision"] == baseline["revision"]
                and index["demo_revision"] == baseline["demo_revision"], "wrong Protected index")
        results = index["projects"]
        require(protected["readme"](results).encode("utf-8") == files["README.md"], "wrong summary")
    keys, references, rows = set(), set(), []
    with tempfile.TemporaryDirectory(prefix="ss-check-boards-") as tmp:
        work = Path(tmp).resolve()
        for board in standard["BOARDS"]:
            projects = (protected["projects"](board, work) if mode == "Protected" else
                        dict(zip(standard["CASES"], standard["projects"](board, work), strict=True)))
            for case, path in projects.items():
                key, names, ref, image = check_pair(board, case, mode, path, files, work, baseline, results)
                if mode == "Standard":
                    model = key.split("/")[0]
                    finish = "TICKS 3" if case == "minimal" else "RESULT 0 FAULTS 0"
                    rows.append(f"|{model}|[{case}]({key}/prebuilt/report.md)|"
                                f"{image['flash']['programmed_bytes']:,}|"
                                f"{image['ram']['loaded_or_reserved']:,}|{finish}|")
                expected.update(names)
                keys.add(key)
                if ref:
                    references.add(ref)
    require(len(references) == len(keys) and set(files) == expected and (mode != "Protected" or set(results) == keys),
            "unexpected package membership")
    if mode == "Standard":
        require(standard["readme"](rows).encode("utf-8") == files["README.md"], "wrong Standard summary")
    return len(keys), len(references)


def verify(archive, *, unpack=None):
    layout = {standard["NAME"]: "Standard", protected["NAME"]: "Protected"}
    require(archive.suffix == ".zip" and archive.stem in layout, "use original ZIP name")
    mode = layout[archive.stem]
    files = read_pack(archive, archive.stem)
    count, matched = check_files(files, mode)
    if unpack is not None:
        target = Path(unpack) / archive.stem
        target.mkdir(exist_ok=False)
        for name, data in files.items():
            path = target / name
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("xb") as stream:
                stream.write(data)
    print(f"PASS {mode} {count} projects, {len(files)} files, {matched} source/config/ELF matches."
          " Offline checks only. No proof, QEMU or hardware rerun.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="*", type=Path, help="original ZIPs with adjacent .zip.sha256")
    parser.add_argument("--unpack", type=Path, help="existing parent for new project folders")
    args = parser.parse_args()
    paths = args.archives or [DEFAULT / (s["NAME"] + ".zip") for s in (standard, protected)]
    for path in paths:
        verify(path, unpack=args.unpack)


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, BadZipFile, KeyError, ValueError, TypeError, IndexError, OSError, struct.error) as error:
        raise SystemExit(f"Board archive check failed: {error or type(error).__name__}") from None
