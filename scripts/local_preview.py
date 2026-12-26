"""Assemble or compare a local engineering preview. Never publish or rebind Alpha evidence."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

import alpha_release as subsets
import alpha_rights
import release as kit
import studio_setup
from kit_layout import require


RECORD = "release.json"
SUMS = "SHA256SUMS.txt"
RIGHTS = "tests/engineering/rights.json"
WINDOWS = kit.DEST.name
ROLES = ("sdk", "examples")


def windows(path, *, current):
    require(path.name == WINDOWS, "expected the normal Windows kit name")
    info = kit.verify(path, expected=kit.checksum_for(path))
    if current:
        require(not kit.git("status", "--porcelain", "--untracked-files=all") and
                info["git"] == kit.git("rev-parse", "HEAD").decode().strip(),
                "use a clean checkout at the kit revision")
    subsets.check_sources(info, info["git"])
    with ZipFile(path) as archive:
        files = {name: archive.read(kit.BASENAME + "/" + name) for name in info["files"]}
    require(subsets.inventory(files) == info["files"], "kit changed during inspection")
    rights = json.loads(files[RIGHTS])
    require(rights == json.loads(alpha_rights.RECORD.read_bytes()) and
            rights["publication"] == "HOLD", "not a local preview rights record")
    alpha_rights.check_payload(rights, set(files), files.__getitem__)
    return info, files


def subset(role, git, files):
    # The source CLI needs the standard subset receipt to export an embedded
    # SDK when neither .git nor the Windows project-sdk.json is present.
    meta = dict(components=kit.VERSION, license="MIT", publication="hold",
                prerelease=True, channel="local-preview", hardware="NOT_RUN")
    return subsets.contents(role, meta, git, files, {})


def setup_name(git):
    return f"SSStudio-Setup-{kit.VERSION}-{git[:7]}.exe"


def zip_name(role):
    return f"SSRTOS-{kit.VERSION}-{role}.zip"


def describe(folder, info, files):
    git = info["git"]
    setup = setup_name(git)
    names = {WINDOWS, kit.VSIX, setup, *(zip_name(role) for role in ROLES)}
    assets = {n: subsets.binding.describe(folder/n) for n in sorted(names)}
    require((folder/kit.VSIX).read_bytes() == files["dist/" + kit.VSIX],
            "VSIX differs from the Windows kit")
    installer = studio_setup.check(folder/setup, folder/WINDOWS)
    installer.update(git=git, entries=len(info["files"]), signed=False)
    require(installer["archive"] == assets[WINDOWS]["sha256"], "installer payload mismatch")
    record = subsets.encode(dict(schema="ssrtos-local-preview-2", version=kit.VERSION,
                                 git=git, license="MIT", authorization="HOLD", public=False,
                                 hardware="NOT_RUN", historical_alpha="NOT_TRANSFERRED",
                                 packages=assets, installer=installer,
                                 distribution_assets={k: info["files"][k] for k in kit.DISTRIBUTION},
                                 rights_record=info["files"][RIGHTS]))
    checks = subsets.binding.checksums({**assets, **subsets.inventory({RECORD: record})})
    return {RECORD: record, SUMS: checks}


def verify(folder):
    folder = folder.resolve(strict=True)
    for item in folder.iterdir():
        require(item.resolve() == item and item.is_file() and item.stat().st_size <= kit.MAX_KIT,
                "unexpected or redirected preview file")
    info, files = windows(folder/WINDOWS, current=False)
    auxiliary = describe(folder, info, files)
    expected = set(json.loads(auxiliary[RECORD])["packages"]) | set(auxiliary) | {WINDOWS+".sha256"}
    require({f.name for f in folder.iterdir()} == expected, "unexpected preview file set")
    for name, body in auxiliary.items():
        require((folder/name).read_bytes() == body, "preview record differs: " + name)
    for role in ROLES:
        require(subsets.read_subset(folder/zip_name(role)) == subset(role, info["git"], files),
                "inconsistent contents for " + role)
    return info["git"]


def pack(path, dest):
    path = path.resolve(strict=True)
    info, files = windows(path, current=True)
    git = info["git"]
    dest = dest if dest else kit.ROOT/"dist"/("preview-"+git[:7])
    require(not dest.exists() and not dest.is_symlink(), "choose a fresh preview destination")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="ss-preview-") as tmp:
        stage = Path(tmp).resolve()/"set"
        stage.mkdir()
        for name in (WINDOWS, WINDOWS+".sha256", kit.VSIX):
            shutil.copyfile(path.parent/name, stage/name)
        for role in ROLES:
            output = stage/zip_name(role)
            kit.write_zip(output, output.stem, subset(role, git, files))
        studio_setup.build(stage/WINDOWS, stage/setup_name(git), kit.checksum_for(path))
        for name, data in describe(stage, info, files).items():
            (stage/name).write_bytes(data)
        require(verify(stage) == git, "preview revision changed")
        stage.rename(dest)
    return dest, git


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--archive", type=Path, help="freshly built Windows ZIP with matching sidecar and VSIX")
    mode.add_argument("--check", type=Path, help="compare an existing local preview to its tracked sources")
    parser.add_argument("--out", type=Path, help="new directory (default dist/preview-<revision>)")
    args = parser.parse_args()
    if args.check and args.out:
        parser.error("--out is only for --archive")
    folder, git = (args.check, verify(args.check)) if args.check else pack(args.archive, args.out)
    print("PASS local preview integrity", folder, git, "HOLD / no board evidence transferred")
