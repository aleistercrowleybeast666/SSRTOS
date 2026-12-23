"""Local comparisons and rejection tests against copies. Never opens serial or debug devices."""
import argparse
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import tempfile
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile, ZipInfo

import alpha_release as a
from alpha_release import binding, kit, require


def check_document_paths(files):
    """Resolve inline Markdown targets against the shipped SDK, never the checkout."""
    paths = set(files)
    for name in files:
        paths.update(p.as_posix() for p in PurePosixPath(name).parents)
    links = 0
    for name, data in files.items():
        if not name.lower().endswith(".md"):
            continue
        fence = ""
        for line in data.decode("utf8").splitlines():
            marker = re.match(r"^\s*(`{3,}|~{3,})", line)
            if marker:
                if not fence:
                    fence = marker[1]
                elif marker[1].startswith(fence):
                    fence = ""
                continue
            if fence:
                continue
            for raw in re.findall(r"\[[^\]\n]*\]\(([^)\s]+)\)", line):
                target = urlsplit(raw.strip("<>"))
                if target.scheme or target.netloc or not target.path:
                    continue
                relative = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(target.path)))
                require(relative in paths, "missing SDK document target " + name + " -> " + relative)
                links += 1
    return links


def check_editor(path):
    """Recheck the exact developer preflight separately from the board transfer."""
    known = binding.load(a.ROOT / (a.FIXTURES + "desktop33.json"))
    require(binding.digest(path) == known["preflight"], "wrong preflight archive")
    records = {a.FIXTURES + name + ".json": (a.ROOT / (a.FIXTURES + name + ".json")).read_bytes()
               for name in a.PREFLIGHT}
    tested = binding.load(a.ROOT / (a.FIXTURES + "studio-storage.json"))
    selected = kit.DISTRIBUTION | {"tests/host/all_examples.py"} | tested["sources"].keys()
    with ZipFile(path) as archive:
        sources = {k: archive.read(kit.BASENAME + "/" + k) for k in selected}
    files = {**records, **sources}
    meta = binding.ident()
    desktop, tools, changed = a.check_desktop(meta, files)
    require(desktop == known and not changed, "expected the exact installed tools")
    count = 0
    for k, raw in files.items():
        data = bytearray(raw)
        data[len(data)//2] ^= 1
        try:
            a.check_desktop(meta, {**files, k: bytes(data)})
        except ValueError:
            count += 1
        else:
            raise ValueError("accepted unreviewed editor or dependency " + k)
    # Simulate compiler-generated metadata drift without touching the archive.
    exe = "dist/SSStudio.exe"
    for index in (0x88, 0xca0f):
        binary = bytearray(files[exe])
        binary[index] ^= 1
        _, inventory, diff = a.check_desktop(meta, {**files, exe: bytes(binary)})
        require(diff == [exe] and inventory[exe]["sha256"] == kit.digest(binary), "lost delivered identity")
    require(binding.digest(path) == known["preflight"], "preflight changed")
    print("PASS", len(tools), "original host components and", count, "refusals. No new board verdict.")


def check(folder):
    meta, git = a.identity()
    names = binding.names(meta)
    records = binding.verify_files(folder, git, meta)
    original = folder / names[a.WINDOWS]
    files, _ = a.windows(original, git, records[original.name]["sha256"], meta)
    n = 0

    def reject(label, fn, *args):
        nonlocal n
        try:
            fn(*args)
        except (ValueError, FileNotFoundError):
            n += 1
            return
        raise AssertionError("accepted " + label)

    sdk = {k: v for k, v in files.items() if k not in kit.DISTRIBUTION}
    print("PASS", check_document_paths(sdk), "local SDK document paths")
    reject("checkout-only file", check_document_paths,
           {"CONTRIBUTING.md": b"[guide](AGENTS.md)"})
    reject("missing nested guide", check_document_paths,
           {"examples/README.md": b"[guide](../docs/missing%20file.md#intro)"})

    # Changes to the source, preflight and the unsigned review worksheets must
    # be caught even if a new SHA256SUMS file accompanies them.
    for name in ("tests/alpha/sector7/cleanup.inc", "tests/alpha/sector7/trace.inc"):
        kit.layout.source_name(name)
        require(name in files, "missing NOR fixture " + name)
    for name in ("tests/alpha/sector7/other.inc", "tests/alpha/cleanup.inc", "examples/trace.inc"):
        reject(name, kit.layout.source_name, name)
    reject("firmware SDK", a.bind_preflight, dict(meta, firmware_sdk="0" * 64), files)
    for key in (*[a.FIXTURES + name + ".json" for name in a.PREFLIGHT], "tools/studio/src/storage.ts",
                "tools/studio/src/messages.ts", "tests/host/studio_storage.cjs", "tests/host/all_examples.py",
                a.FIXTURES + "installed34.json"):
        reject(key, a.bind_preflight, meta, {**files, key: b"changed"})
    evidence = a.evidence(files)
    db = json.loads(files[a.INDEX])
    for row in (db["checks"][0], db["superseded"][0]["original"]):
        path = row["record"]
        require(evidence[path] == binding.describe(a.ROOT / path), "record byte count or hash")
        reject("modified record", a.evidence, {**files, path: files[path] + b" "})
        reject("missing record", a.evidence, {k: v for k, v in files.items() if k != path})
    db["checks"].append(db["superseded"][0]["original"])
    reject("repurposed historical record", a.evidence, {**files, a.INDEX: a.encode(db)})
    for key in kit.BINARIES:
        reject(key, a.bind_preflight, meta, {**files, "dist/" + key: b"changed"})
    for k in sorted(kit.DISTRIBUTION - {"dist/" + b for b in kit.BINARIES}):
        data = bytearray(files[k])
        data[len(data) // 2] ^= 1
        reject(k, a.bind_preflight, meta, {**files, k: bytes(data)})
    contents = a.read_subset(folder / names["verification"])
    schedule = "examples/dual_storage/system.toml"
    require(schedule in evidence and schedule in contents, "missing published dual-storage schedule")
    a.check_verification(contents, evidence)
    reject("omitted verification schedule", a.check_verification,
           {k: v for k, v in contents.items() if k != schedule}, evidence)
    different = bytearray(contents[schedule])
    different[0] ^= 1
    reject("same-size change to verification schedule", a.check_verification,
           {**contents, schedule: bytes(different)}, evidence)
    print("PASS", len(evidence), "release evidence entries in verification ZIP")
    forms = {k[7:]: v for k, v in contents.items() if k.startswith("review/")}
    inputs = a.form_sources(forms, files)
    for key in sorted(forms):
        reject(key, a.form_sources, {**forms, key: forms[key] + b","}, files)
    reject("review input", a.form_sources, forms, {**files, next(iter(inputs)): b"changed"})
    reject("role", a.contents, "debug", meta, git, files, forms)
    reject("wrong Git", binding.verify_files, folder, "0" * 40, meta)
    reject("different prerelease", binding.verify_files, folder, git, dict(meta, prerelease=False))
    for name in ("dist/WebView2Loader.dll", "notices/rust/COPYRIGHT-library.html",
                 "docs/licenses/esbuild-0.25.12/LICENSE", "unexpected/lfs.c"):
        changed = {**files, name: b"changed"}
        reject("rights " + name, a.alpha_rights.check_payload, binding.load(a.alpha_rights.RECORD),
               set(changed), changed.__getitem__)

    with tempfile.TemporaryDirectory(prefix="ss-set-") as tmp:
        root = Path(tmp).resolve()
        path = root / "small.zip"
        for paths in (("other/README",), ("small/a", "small/A"), ("small/../a",), ("small/con",)):
            with ZipFile(path, "w") as z:
                for key in paths:
                    item = ZipInfo(key)
                    item.external_attr = 0o100644 << 16
                    z.writestr(item, b"fixture")
            reject("subset member", a.read_subset, path)
        with ZipFile(path, "w") as z:
            item = ZipInfo("small/file")
            item.external_attr = 0o120777 << 16
            z.writestr(item, b"link")
        reject("unexpected member type", a.read_subset, path)
        for kind, name in names.items():
            if kind == a.WINDOWS:
                continue
            target = root / name
            kit.write_zip(target, target.stem, a.contents(kind, meta, git, files, forms))
            require(binding.describe(target) == records[name], "non-reproducible subset " + name)
        folder_copy = root / "check"
        folder_copy.mkdir()
        for name in records:
            shutil.copyfile(folder / name, folder_copy / name)
        shadow = folder_copy / "unlisted.bin"
        shadow.write_bytes(b"fixture")
        reject("unlisted content", a.safe_set, folder_copy, names)
        shadow.unlink()
        summary = folder_copy / binding.SUMMARY
        saved = binding.load(summary)

        def replace_manifest(data):
            summary.write_bytes(a.encode(data))
            current = {**data["packages"], binding.SUMMARY: binding.describe(summary)}
            (folder_copy / binding.CHECKSUMS).write_bytes(binding.checksums(current))
            binding.verify_files(folder_copy, git, meta)

        replace_manifest(dict(saved, public=True))
        reject("public with recalculated sums", a.verify, folder_copy)
        target = folder_copy / names["examples"]
        wrong = a.read_subset(target)
        wrong["examples/dual_storage/system.toml"] += b"# changed\n"
        # Recalculate the subset manifest and checksums, leaving the same claimed Git.
        manifest = a.binding.load(folder / binding.SUMMARY)
        payload = {k: v for k, v in wrong.items() if k not in (a.PACKAGE, a.SUMS)}
        payload[a.PACKAGE] = a.encode(dict(schema="ssrtos-subset-1", role="examples",
                                             release=meta, git=git, files=a.inventory(payload)))
        payload[a.SUMS] = binding.checksums(a.inventory(payload))
        kit.write_zip(target, target.stem, payload)
        manifest["packages"][target.name] = binding.describe(target)
        replace_manifest(manifest)
        reject("changed template with recalculated manifests", a.verify, folder_copy)
    print("PASS three byte-identical subset rebuilds and", n, "refusals. No device access.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--assets", type=Path)
    mode.add_argument("--editor", type=Path, help="original preflight ZIP, no publication or device access")
    args = parser.parse_args()
    if args.editor:
        check_editor(args.editor.resolve())
    else:
        check(args.assets.resolve())
