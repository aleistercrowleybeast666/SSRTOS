"""Build and verify a local evaluation set. Does not upload, sign, tag or publish."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZipFile

import alpha_rights
import release as kit
from kit_layout import require

ROOT = kit.ROOT
sys.path.insert(0, str(ROOT / "website"))
import binding

WINDOWS = "windows-x64"
PACKAGE = "_release/manifest.json"
SUMS = "_release/SHA256SUMS.txt"
# The editor, both CLI executables and VSIX are pinned to the relocated
# installation, not to the older pre-storage developer package.
PREFLIGHT = {
    "desktop33": "452e3a2c053d5981d89023430593580ff5edd98018fa5694c86a474e1fd2271c",
    "templates33": "462c98a54fbc56f26f6cd8ff469288673fdc0b1429da3a5d206611d817febf0e",
    "frontend34": "7a43b6dba027c6da28d0c5ba0828e8087da40d971da376d93d207f26d0611474",
    "studio-storage": "43514a3657cda0dca15597c0933f909fb3d7577edb45724bdc79eb18ed2a0e56",
}
FORM_INDEX = "da659d1960ac994c1b09cd500253967fb59601695d5928097356937920690cb5"
FORM_FILES = {"forms.sha256", "inputs.sha256", "README.txt", "functions.csv", "unsafe_asm.csv",
              "review-functions.csv", "review-sites.csv", "review-claims.csv", "source_review.json",
              "projections.csv"}
FIXTURES = "tests/alpha/results/"
DOCS = {"LICENSE", "THIRD_PARTY.md", "docs/withheld.json", "tests/engineering/rights.json", "CHANGELOG.md", "docs/ALPHA_RELEASE.md", "docs/LICENSE_REVIEW.md", "docs/KNOWN_ISSUES.md",
        "docs/STORAGE.md", "docs/DEPENDENCIES.md", "docs/dependencies.json", "website/release.json"}
INDEX = "tests/acceptance/validation/current.json"
PROOFS = [INDEX, "docs/acceptance/MATRIX.md", "docs/acceptance/CURRENT.html", "docs/acceptance/TRACEABILITY.md",
          "docs/acceptance/ALPHA_TIMING.md", "docs/acceptance/ALPHA_SUPPLY.md", "docs/acceptance/QUALITY.md",
          "tests/acceptance/engineering.py", "examples/dual_storage/system.toml", "tests/alpha/NIGHT.md",
          "tests/alpha/CLOSEOUT.md", "tests/alpha/MONITOR.md", "tests/alpha/LINKS.md", "tests/alpha/REBUILD31.md",
          "tests/alpha/FOUR_BOARDS.md", "tests/alpha/FIELD30.md", "docs/ALPHA_REVIEW.md",
          "docs/ALPHA_RELEASE.md", "docs/PERFORMANCE.md", "docs/KNOWN_ISSUES.md",
          FIXTURES + "impact.json", FIXTURES + "rights.json", FIXTURES + "installed34.json",
          FIXTURES + "rebuild31.json", FIXTURES + "endpoints.json", FIXTURES + "field30.json",
          *[FIXTURES + name + ".json" for name in PREFLIGHT]]
MAX_SUMMARY = 128 * 1024


def encode(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def inventory(data):
    return {name: dict(sha256=kit.digest(b), bytes=len(b)) for name, b in data.items()}


def identity():
    meta = binding.ident()
    git = binding.revision()
    require(git and meta["publication"] == "hold" and meta["prerelease"], "local preview only")
    return meta, git


def check_sources(info, git):
    require(info["git"] == git, "Windows SDK and release Git differ")
    if (ROOT / kit.MANIFEST).exists():
        require(kit.check_installed(ROOT) == info, "installed SDK does not match the release set")
        return
    tracked = kit.source_snapshot(git)
    # kit.verify checks the closed registry against Cargo.lock and the SDK
    # snapshot against all its files before this source comparison.
    allowed = {kit.sdk.MANIFEST,kit.sdk.CONFIG} | {k for k in info["files"] if k.startswith("registry/")}
    allowed |= set(kit.DISTRIBUTION) | {k for k in binding.load(alpha_rights.RECORD)["assets"]
                                      if k.startswith("notices/")}
    require((tracked.keys() | allowed) == info["files"].keys() and
            all(info["files"][k] == item for k, item in inventory(tracked).items()),
            "Windows source or asset set differs from Git")


def check_desktop(meta, files):
    records = {}
    for name, expected in PREFLIGHT.items():
        raw = files.get(FIXTURES + name + ".json", b"")
        require(kit.digest(raw) == expected, "missing or changed preflight " + name)
        records[name] = json.loads(raw)
    desktop, editor = records["desktop33"], records["studio-storage"]
    ui, examples = records["frontend34"], records["templates33"]
    tools = inventory({k: files[k] for k in kit.DISTRIBUTION})
    expected = desktop["assets"]
    require(tools.keys() == expected.keys(), "desktop component set drift")
    changed = sorted(k for k, v in tools.items() if v != expected[k])
    require(changed in ([], ["dist/SSStudio.exe"]), "host binary, web bundle or VSIX differs from preflight")
    script = files.get("tests/host/all_examples.py", b"")
    cli = tools["dist/ss.exe"]["sha256"]
    key = "dist/web/studio.js"
    require(desktop["sdk"] == meta["firmware_sdk"] == examples["sdk"] == ui["sdk"]
            and desktop["preflight"] == ui["kit"] and ui["cli"] == cli
            and examples["source"] == dict(archive=desktop["preflight"], git=desktop["git"], cli=cli,
                                          runner=dict(sha256=kit.digest(script), bytes=len(script)))
            and len(examples["images"]) == 81 and desktop["extension"]["commands"] == 23
            and desktop["native"]["ok"] is True and len(set(desktop["native"]["checked"])) == 15
            and editor["current"] == tools[key] and ui["bundle"] == tools[key]["sha256"]
            and ui["frontend"] == editor["frontend"] and len(ui["frontend"]) == 33
            and all(k in files and kit.digest(files[k]) == digest for k, digest in editor["sources"].items()),
            "different SDK, templates or editor tests")
    # Only this reviewed .NET Framework build layout. Compare the complete old
    # hash after substituting the old timestamp and unique module ID in memory.
    # No delivered bytes or raw checksums are replaced.
    exe = bytearray(files["dist/SSStudio.exe"])
    stamp = 0x88
    guid = 0xca00
    require(len(exe) == 68608 and exe[stamp-8:stamp-4] == b"PE\0\0"
            and exe[0x5b54:0x5b58] == b"BSJB" and exe[0x5ba8:0x5bae] == b"#GUID\0"
            and 0x5b54 + int.from_bytes(exe[0x5ba0:0x5ba4], "little") == guid
            and int.from_bytes(exe[0x5ba4:0x5ba8], "little") == 16, "unreviewed Studio layout")
    exe[stamp:stamp+4] = bytes.fromhex("0ebb2a6b")
    exe[guid:guid+16] = bytes.fromhex("e6e0358bd696a34da3882f6c9b3f459f")
    require(kit.digest(exe) == expected["dist/SSStudio.exe"]["sha256"], "Studio program differs from preflight")
    return desktop, tools, changed


def bind_preflight(meta, files):
    desktop, tools, changed = check_desktop(meta, files)
    binding_file = FIXTURES + "installed34.json"
    require(binding_file in files, "the installed CAN_PLL CLI still needs both physical retests")
    installed = json.loads(files[binding_file])
    require(desktop["git"] == installed["git"] and set(installed["boards"]) == {"f407ve", "h743zi"}
            and json.loads(files["website/release.json"]) == meta, "preflight binding mismatch")
    require(installed["cli"] == {"dist/" + n: kit.digest(files["dist/" + n]) for n in kit.BINARIES},
            "CLI differs from installed hardware check, reassess reuse")
    for board, row in installed["boards"].items():
        require(row["source"]["sdk"] == desktop["sdk"] and row["program"]["verified"] is True
                and row["program"]["artifact"] == "PASS" and row["program"]["mode"] == "Standard"
                and row["observation"]["matched_elf"] is True and row["observation"]["elf"] == row["program"]["elf"],
                "missing installed readback for " + board)
    return dict(source=desktop["git"], original=desktop["preflight"], assets=tools,
                changed=changed, checks=PREFLIGHT, hardware=kit.digest(files[binding_file]),
                studio_comparison="preflight-exe-with-COFF-time-and-module-ID-restored-in-memory")


def windows(path, git, digest, meta):
    info = kit.verify(path, expected=digest)
    check_sources(info, git)
    with ZipFile(path) as archive:
        files = {key: archive.read(kit.BASENAME + "/" + key) for key in info["files"]}
    require(inventory(files) == info["files"], "kit changed during inspection")
    alpha_rights.check_payload(binding.load(alpha_rights.RECORD), set(files), files.__getitem__)
    return files, bind_preflight(meta, files)


def fresh_forms():
    sys.path.insert(0, str(ROOT / "tests/alpha"))
    import review_packet
    return review_packet.packet()[0]


def form_sources(forms, files):
    require(forms.keys() == FORM_FILES and kit.digest(forms["forms.sha256"]) == FORM_INDEX,
            "recheck review packet inputs and approval status")
    require(binding.checksums(inventory({k: v for k, v in forms.items() if k != "forms.sha256"}))
            == forms["forms.sha256"], "review forms differ from blank originals")
    inputs = {}
    for line in forms["inputs.sha256"].decode("utf8").splitlines():
        digest, path = line.split("  ")
        require(path not in inputs and path in files and kit.digest(files[path]) == digest,
                "review inputs differ from release")
        inputs[path] = files[path]
    return inputs


def payload(kind, files, forms):
    if kind == "sdk":
        return {k: v for k, v in files.items() if k not in kit.DISTRIBUTION | {kit.sdk.MANIFEST}}
    shared = {k: v for k, v in files.items() if k in DOCS or k.startswith(("docs/licenses/", "notices/"))}
    require(DOCS <= shared.keys(), "missing release documentation")
    if kind == "examples":
        selected = {k: v for k, v in files.items() if k.startswith(("examples/", "community/"))}
        require("examples/dual_storage/system.toml" in selected and "examples/README.md" in selected,
                "incomplete examples set")
    else:
        require(kind == "verification", "unrecognised package role")
        selected = {k: v for k, v in files.items() if k.startswith(("docs/", "tests/"))}
        # Website inputs can live outside docs/ and tests/ (e.g. the storage schedule).
        selected.update({k: files[k] for k in evidence(files)})
        selected.update(form_sources(forms, files))
        selected.update({"review/" + k: v for k, v in forms.items()})
    return {**selected, **shared}


def contents(kind, meta, git, files, forms):
    items = payload(kind, files, forms)
    require(not set(items).intersection(kit.DISTRIBUTION | {kit.MANIFEST, PACKAGE, SUMS}),
            "derivative package contains host distribution or shadow manifest")
    for name, data in items.items():
        kit.layout.public_data(name, data)
    record = dict(schema="ssrtos-subset-1", role=kind, release=meta, git=git, files=inventory(items))
    items[PACKAGE] = encode(record)
    items[SUMS] = binding.checksums(inventory(items))
    return items


def read_subset(path):
    prefix = path.stem + "/"
    result = {}
    total = 0
    with ZipFile(path) as archive:
        for info in archive.infolist():
            name = info.filename
            kit.validate_name(name)
            require(info.orig_filename == name and name.startswith(prefix)
                    and info.external_attr >> 28 == 8, "incorrect subset root or member type")
            key = name[len(prefix):]
            total += info.file_size
            require(info.file_size <= kit.MAX_MEMBER and total <= kit.MAX_KIT
                    and key not in result, "oversized or duplicate subset entry")
            result[key] = archive.read(info)
    require(result and len(result) == len({k.casefold() for k in result}), "empty or ambiguous subset")
    return result


def evidence(files):
    """Include the original as well as the active records, bound to their actual bytes."""
    required = set(PROOFS)
    require(required <= files.keys(), "missing preview evidence")
    index = json.loads(files[INDEX])
    require(index["schema"] == 1 and index["checks"] and index["superseded"], "missing acceptance history")
    seen = set()
    for row in [*index["checks"], *(r["original"] for r in index["superseded"])]:
        path = row["record"]
        require(row["id"] not in seen and path.startswith(("tests/", "docs/"))
                and path in files and kit.digest(files[path]) == row["sha256"], "stale acceptance record")
        seen.add(row["id"])
        required.add(path)
    required.update(k for k in files if k.startswith(FIXTURES) and k.endswith(".json"))
    return inventory({k: files[k] for k in sorted(required)})


def check_verification(items, expected):
    """A reviewer must find every indexed input in the verification ZIP itself."""
    for name, entry in expected.items():
        require(name in items and len(items[name]) == entry["bytes"] and kit.digest(items[name]) == entry["sha256"],
                "missing or different verification input " + name)


def manifest(meta, git, assets, files, tools):
    return dict(schema="ssrtos-release-1", release=meta, identity=binding.digest(binding.CONFIG),
                git=git, packages=assets, evidence=evidence(files),
                preflight=tools, review=dict(independent=False, blank=FORM_INDEX),
                authorization="HOLD", public=False)


def safe_set(folder, names):
    expected = set(names.values()) | {binding.SUMMARY, binding.CHECKSUMS}
    other = {item.name for item in folder.iterdir()} - expected
    require(not other or (other == {"site"} and (folder / "site").is_dir()),
            "keep only the four ZIPs, two inventories and optional site here")
    for name in expected:
        path = folder / name
        limit = kit.MAX_KIT if name.endswith(".zip") else MAX_SUMMARY
        require(path.is_file() and path.resolve() == path and 0 < path.stat().st_size <= limit,
                "missing, redirected or oversized release member " + name)


def verify(folder, review=False):
    meta, git = identity()
    names = binding.names(meta)
    folder = folder.resolve()
    safe_set(folder, names)
    records = binding.verify_files(folder, git, meta)
    assets = {k: records[k] for k in names.values()}
    win = names[WINDOWS]
    files, tools = windows(folder / win, git, assets[win]["sha256"], meta)
    expected = manifest(meta, git, assets, files, tools)
    require((folder / binding.SUMMARY).read_bytes() == encode(expected),
            "changed release identity, evidence or approval")
    counts = {WINDOWS: len(files) + 1}
    for kind, name in names.items():
        if kind == WINDOWS:
            continue
        items = read_subset(folder / name)
        forms = {k[7:]: v for k, v in items.items() if k.startswith("review/")}
        if kind == "verification":
            check_verification(items, expected["evidence"])
            if review:
                require(forms == fresh_forms(), "regenerated review packet differs")
        require(items == contents(kind, meta, git, files, forms), "wrong contents for " + kind)
        counts[kind] = len(items)
    require(binding.verify_files(folder, git, meta) == records, "release changed during checks")
    print("PASS", meta["tag"], git, "files", counts, "desktop delta", tools["changed"])
    print("HOLD local evaluation only. Checksums validate bytes. No independent review or publication.")


def pack(path, out):
    require(not out.exists(), "choose a new output directory")
    meta, git = identity()
    require(not kit.git("status", "--porcelain", "--untracked-files=all"), "commit changes before packaging")
    names = binding.names(meta)
    digest = kit.checksum_for(path)
    files, tools = windows(path, git, digest, meta)
    forms = fresh_forms()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".ssrtos-build-") as tmp:
        folder = Path(tmp) / meta["tag"]
        folder.mkdir()
        for kind, name in names.items():
            if kind == WINDOWS:
                shutil.copyfile(path, folder / name)
                require(binding.digest(folder / name) == digest, "Windows package changed")
            else:
                kit.write_zip(folder / name, Path(name).stem, contents(kind, meta, git, files, forms))
        assets = {k: binding.describe(folder / k) for k in names.values()}
        summary = folder / binding.SUMMARY
        summary.write_bytes(encode(manifest(meta, git, assets, files, tools)))
        sums = {**assets, binding.SUMMARY: binding.describe(summary)}
        (folder / binding.CHECKSUMS).write_bytes(binding.checksums(sums))
        verify(folder)
        require(identity() == (meta, git) and not out.exists()
                and not kit.git("status", "--porcelain"), "changed workspace or existing destination")
        folder.rename(out)
        print("PASS candidate written", out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", type=Path, metavar="DIRECTORY")
    mode.add_argument("--windows", type=Path, metavar="ZIP")
    parser.add_argument("--out", type=Path, help="fresh destination for the release set")
    parser.add_argument("--review", action="store_true", help="also regenerate review forms using local parsers")
    args = parser.parse_args()
    if args.verify:
        require(not args.out, "output directory is only for a new set")
        verify(args.verify, args.review)
    else:
        require(args.out and not args.review, "use --windows with --out")
        pack(args.windows, args.out.absolute())


if __name__ == "__main__":
    main()
