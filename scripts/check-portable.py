"""Verify the unpacked R1 files. No network, firmware, probes or compiler required.
Run only from a trusted copy. The checksum list detects changes, not provenance.
Optional --archives NEW_DIR repacks the original three ZIPs for the SDK tests.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import sys

ROOT = Path(__file__).resolve().parent
REPORT = "PORTABLE.json"
LOOSE = {"START.html", REPORT, "check-files.py"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def trees():
    version = json.loads((ROOT / REPORT).read_bytes())["version"]
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "invalid version")
    return tuple(f"SSRTOS-{version}-{kind}" for kind in ("windows-x64", "boards", "protected-boards"))


def verify():
    parts = trees()
    paths = {}
    indexed = set()
    for line in (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        checksum, sep, name = line.partition("  ")
        rel = PurePosixPath(name)
        require(sep and re.fullmatch("[0-9a-f]{64}", checksum) and rel.parts
                and rel.as_posix() == name and ".." not in rel.parts
                and not re.search(r'[\\:\x00-\x1f]', name) and name.casefold() not in indexed
                and (name in LOOSE or rel.parts[0] in parts), "invalid checksum entry")
        indexed.add(name.casefold())
        path = ROOT / name
        require(path.resolve(strict=True) == path and path.is_file(), "unexpected file " + name)
        require(sha256(path.read_bytes()).hexdigest() == checksum, "changed file " + name)
        paths[name] = path
    require(LOOSE <= paths.keys(), "missing handover files")
    data = json.loads(paths[REPORT].read_bytes())
    inventory = json.loads(paths[parts[0] + "/manifest.json"].read_bytes())
    require(data["schema"] == "ssrtos-portable-v1" and data["git"] == inventory["git"]
            and data["version"] == inventory["version"],
            "handover belongs to another SDK")
    packages = {row["file"]: row for row in data["packages"].values()}
    require(set(packages) == {prefix + ".zip" for prefix in parts}, "wrong package list")
    for tree in parts:
        count = sum(name.startswith(tree + "/") for name in paths)
        require(packages[tree + ".zip"]["entries"] == count > 0, "wrong member count " + tree)
    sdk = parts[0]
    for folder in parts:
        names = {p[len(folder)+1:] for p in paths if p.startswith(folder + "/")}
        meta = "manifest.json" if folder == sdk else "sha256.json"
        source = inventory["files"] if folder == sdk else json.loads(paths[folder + "/" + meta].read_bytes())
        require(names == set(source) | {meta}, "incomplete member list " + folder)
    print(f"PASS {len(paths)} listed files, revision {data['git']}. Additional files outside the list are ignored.")
    return paths, packages


def restore(directory, paths, packages):
    # Use exactly the verified members, so new build outputs are never copied.
    sys.dont_write_bytecode = True
    parts = trees()
    sys.path.insert(0, str(ROOT / parts[0] / "scripts"))
    import release
    require(not directory.exists(), "use a new directory for the three ZIPs")
    output = {}
    for tree in parts:
        blob = BytesIO()
        name = tree + ".zip"
        content = {path[len(tree)+1:]: file.read_bytes() for path, file in paths.items()
                   if path.startswith(tree + "/")}
        release.write_zip(blob, tree, content)
        checksum = sha256(blob.getvalue()).hexdigest()
        require(checksum == packages[name]["sha256"],
                "zip encoding differs for " + name + ". Check Python and zlib versions.")
        output[name] = blob.getvalue()
        output[name + ".sha256"] = f"{checksum}  {name}\n".encode("ascii")
    directory.mkdir()
    for name, payload in output.items():
        with (directory / name).open("xb") as stream:
            stream.write(payload)
    print("PASS reproduced all three source archives with their original SHA-256 values")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archives", type=Path, metavar="NEW_DIR",
                        help="also reconstruct the original SDK and example archives")
    options = parser.parse_args()
    paths, packages = verify()
    if options.archives is not None:
        restore(options.archives.resolve(), paths, packages)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        raise SystemExit("FAIL " + str(error)) from error
