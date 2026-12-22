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
# The 17 VSIX members were compared with the previous preflight. The sole
# payload change is extension/out/web/studio.js, also verified by kit_layout.
PRIOR_VSIX = "9af48f1003b26cf8a2b181fecb34377fe251b31ceb274a0ac3f9e8480baf7b96"
EDITOR_VSIX = "e3cf37473705e03d3d92cfd957b60de2c179a153704de0a419c633e00a81de5a"
STUDIO_CHECK = "43514a3657cda0dca15597c0933f909fb3d7577edb45724bdc79eb18ed2a0e56"
FORM_INDEX = "8f8894b7d9d7d8828e8869bee88f09e07c7b3269972bb2632230301ab50f7e3e"
FORM_FILES = {"forms.sha256", "inputs.sha256", "README.txt", "functions.csv", "unsafe_asm.csv",
              "review-functions.csv", "review-sites.csv", "review-claims.csv", "source_review.json",
              "projections.csv"}
FIXTURES = "tests/alpha/results/"
DOCS = {"CHANGELOG.md", "docs/ALPHA_RELEASE.md", "docs/LICENSE_REVIEW.md", "docs/KNOWN_ISSUES.md",
        "docs/STORAGE.md", "docs/DEPENDENCIES.md", "docs/dependencies.json", "website/release.json"}
PROOFS = ["tests/acceptance/validation/current.json", "docs/acceptance/MATRIX.md",
          FIXTURES + "impact.json", FIXTURES + "rights.json", FIXTURES + "installed.json",
          FIXTURES + "desktop.json", FIXTURES + "studio-storage.json", FIXTURES + "rebuild.json"]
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
    allowed = set(kit.DISTRIBUTION) | {k for k in binding.load(alpha_rights.RECORD)["assets"]
                                      if k.startswith("notices/")}
    require((tracked.keys() | allowed) == info["files"].keys() and
            all(info["files"][k] == item for k, item in inventory(tracked).items()),
            "Windows source or asset set differs from Git")


def preflight_delta(desktop, files):
    expected = desktop["assets"]
    tools = inventory({k: files[k] for k in kit.DISTRIBUTION})
    require(tools.keys() == expected.keys(), "desktop component set drift")
    changed = sorted(k for k, v in tools.items() if v != expected[k])
    key = "dist/web/studio.js"
    log = files.get(FIXTURES + "studio-storage.json", b"")
    require(kit.digest(log) == STUDIO_CHECK, "missing or changed editor regression")
    checked = json.loads(log)
    vsix = "dist/" + kit.VSIX
    require(changed in ([vsix, key], ["dist/SSStudio.exe", vsix, key])
            and expected[vsix]["sha256"] == PRIOR_VSIX and tools[vsix]["sha256"] == EDITOR_VSIX
            and checked["previous"] == expected[key]
            and checked["current"] == tools[key] and checked["native"]["ok"] is True
            and all(k in files and kit.digest(files[k]) == digest for k, digest in checked["sources"].items()),
            "recheck changed host tool, editor sources or extension")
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
    exe[stamp:stamp+4] = bytes.fromhex("2d372a6b")
    exe[guid:guid+16] = bytes.fromhex("760aaf987755b24785161f693f963372")
    require(kit.digest(exe) == expected["dist/SSStudio.exe"]["sha256"], "Studio program differs from preflight")
    return tools, changed


def bind_preflight(meta, files):
    def load(name):
        return json.loads(files[FIXTURES + name + ".json"])

    desktop, installed = load("desktop"), load("installed")
    require(desktop["sdk"] == meta["firmware_sdk"] and desktop["git"] == installed["git"]
            and json.loads(files["website/release.json"]) == meta, "preflight binding mismatch")
    require(installed["cli"] == {"dist/" + n: kit.digest(files["dist/" + n]) for n in kit.BINARIES},
            "CLI differs from installed hardware check, reassess reuse")
    tools, changed = preflight_delta(desktop, files)
    return dict(source=desktop["git"], original=desktop["preflight"], assets=tools,
                changed=changed, studio_receipt=STUDIO_CHECK,
                studio_comparison="editor-and-vsix-regression-plus-preflight-exe-with-COFF-time-and-module-ID-restored-in-memory")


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
        return {k: v for k, v in files.items() if k not in kit.DISTRIBUTION}
    shared = {k: v for k, v in files.items() if k in DOCS or k.startswith(("docs/licenses/", "notices/"))}
    require(DOCS <= shared.keys(), "missing release documentation")
    if kind == "examples":
        selected = {k: v for k, v in files.items() if k.startswith(("examples/", "community/"))}
        require("examples/dual_storage/system.toml" in selected and "examples/README.md" in selected,
                "incomplete examples set")
    else:
        require(kind == "verification", "unrecognised package role")
        selected = {k: v for k, v in files.items() if k.startswith(("docs/", "tests/"))}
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


def manifest(meta, git, assets, files, tools):
    return dict(schema="ssrtos-release-1", release=meta, identity=binding.digest(binding.CONFIG),
                git=git, packages=assets, evidence=inventory({k: files[k] for k in PROOFS}),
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
    require((folder / binding.SUMMARY).read_bytes() == encode(manifest(meta, git, assets, files, tools)),
            "changed release identity, evidence or approval")
    counts = {WINDOWS: len(files) + 1}
    for kind, name in names.items():
        if kind == WINDOWS:
            continue
        items = read_subset(folder / name)
        forms = {k[7:]: v for k, v in items.items() if k.startswith("review/")}
        if review and kind == "verification":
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
