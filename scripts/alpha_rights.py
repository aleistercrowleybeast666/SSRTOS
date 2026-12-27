"""Verify provenance and notice completeness for a LOCAL preview. Never grants publication rights."""
import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import tarfile
import tomllib
from zipfile import ZipFile

import release
from kit_layout import require

ROOT = release.ROOT
RECORD = ROOT / "tests/engineering/rights.json"
PROJECT = "LICENSE"
BUNDLER = "docs/licenses/esbuild-0.25.12/LICENSE"
EXT = "tools/vscode/LICENSE.txt"
WORKSPACE = tomllib.loads((ROOT / "Cargo.toml").read_text("utf8"))["workspace"]
CRATES = [d + "/Cargo.toml" for d in WORKSPACE["members"]]
DRIVERS = {
    "examples/driver/driver.toml": "echo",
    "examples/driver/system.toml": "echo",
    "community/structure/counter/driver.toml": "counter",
}
VOID = "docs/licenses/void-1.0.2/LICENSE-MIT"
TIMELINE = ["Cargo.lock", "tools/frontend/package-lock.json", "docs/dependencies.json", "scripts/ui-tools.ps1",
            "scripts/requirements-esp.txt", "tests/assurance/requirements-win.lock", "tests/hardware/media_fixture.py",
            VOID, PROJECT, "THIRD_PARTY.md", release.layout.WITHHELD, BUNDLER, EXT,
            "Cargo.toml", *CRATES, "tools/vscode/package.json", *DRIVERS, "tools/vscode/media/logo.png",
            "website/mark.svg", "scripts/write-icon.ps1"]
BINDINGS = {"WebView2-LICENSE.txt": "LICENSE.txt", "WebView2-NOTICE.txt": "NOTICE.txt",
            "WebView2Loader.dll": "runtimes/win-x64/native/WebView2Loader.dll",
            **{f"Microsoft.Web.WebView2.{n}.dll": f"lib/net462/Microsoft.Web.WebView2.{n}.dll"
               for n in ("Core", "WinForms")}}
PENDING = ["preview-publication-approval"]

def digest(data):
    return sha256(data).hexdigest()


def index():
    return json.loads((ROOT / "docs/dependencies.json").read_bytes())


def snapshot():
    return {k: digest((ROOT / k).read_bytes()) for k in TIMELINE}


def notices(tools, entries):
    """Compare notice files in the packager to the original Cargo archive bytes."""
    locked = release.license_files()
    cache = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "registry/cache"
    for p in entries["cargo"]:
        key = f"{p['name']}-{p['version']}"
        archive = next((t for t in cache.glob("*/" + key + ".crate")
                        if digest(t.read_bytes()) == p["sha256"]), None)
        require(archive is not None, "absent or changed .crate " + key)
        prefix = "notices/cargo/" + key + "/"
        with tarfile.open(archive, "r:gz") as source:
            for name, body in locked.items():
                if name.startswith(prefix) and key != "void-1.0.2":
                    member = source.getmember(name.removeprefix("notices/cargo/"))
                    require(member.isfile() and member.size == len(body) and source.extractfile(member).read() == body,
                            "Cargo notice differs from archive " + name)
    package = entries["webview"][0]
    web = tools / ("SSRTOS-Cache/webview2-" + package["version"] + ".nupkg")
    require(digest(web.read_bytes()) == package["sha256"], "WebView2 package changed")
    with ZipFile(web) as z:
        for file, member in BINDINGS.items():
            data = z.read(member)
            require((ROOT / "tools/studio/out" / file).read_bytes() == data, "unverified SDK asset " + file)
            locked["dist/" + file] = data
    ui = tools / "SSRTOS-UI"
    require((ui / "package-lock.json").read_bytes() == (ROOT / "tools/frontend/package-lock.json").read_bytes()
            and (ui / "node_modules/esbuild/LICENSE.md").read_bytes() == (ROOT / BUNDLER).read_bytes(),
            "unverified frontend toolchain")
    return dict(sorted((n, digest(b)) for n, b in locked.items()))


def base():
    entries = index()
    return dict(schema="ssrtos-rights-2", license="MIT", withheld=17, publication="HOLD", blockers=PENDING,
                inputs=snapshot(), counts={n: len(entries[n]) for n in ("cargo", "npm", "webview", "esptool", "review")},
                cargo_terms=dict(Counter(p["license"] for p in entries["cargo"])),
                webview_package=entries["webview"][0]["sha256"], archive_comparisons=len(entries["cargo"]),
                bundled_tools=[], optional_filesystem_sources_distributed=False)


def check(record):
    require({k: v for k, v in record.items() if k != "assets"} == base(),
            "rights record changed, repeat source and rights review")
    def read(name):
        return (ROOT / name).read_bytes()

    release.layout.license_texts(read)
    banned = release.layout.withheld(read)
    require(len(banned) == record["withheld"], "wrong number of withheld files")
    for name in json.loads(read(release.layout.WITHHELD))["files"]:
        if (ROOT / name).is_file():
            release.layout.eligible(name, read(name), banned)
    require(WORKSPACE["package"].get("license") == "MIT" and len(CRATES) == 15 and
            all(tomllib.loads(read(n).decode())["package"].get("license") == {"workspace": True}
                for n in CRATES), "missing Cargo MIT metadata")
    require(json.loads(read("tools/vscode/package.json")).get("license") == "MIT", "extension license")
    for name, expected in DRIVERS.items():
        data = tomllib.loads(read(name).decode())
        if name.endswith("/system.toml"):
            data, = [d for app in data["apps"] for d in app.get("drivers", [])]
        require(data.get("license") == "MIT" and data["name"] == expected, "unreviewed driver package")
    assets = record["assets"]
    release.layout.notice_sources(assets, lambda n: (ROOT / n).read_bytes())
    require({k for k in assets if k.startswith("dist/")} == {"dist/" + n for n in BINDINGS}
            and sum(n.startswith("notices/cargo/") for n in assets) == 120
            and sum(n.startswith("notices/rust/") for n in assets) == 13 and len(assets) == 138
            and "notices/cargo/unicode-ident-1.0.27/LICENSE-UNICODE" in assets
            and assets["notices/cargo/void-1.0.2/LICENSE-MIT"] == record["inputs"][VOID]
            and all(len(v) == 64 and len(bytes.fromhex(v)) == 32 for v in assets.values()),
            "incomplete distribution asset inventory")


def check_payload(record, names, read):
    check(record)
    required = {**record["inputs"], **record["assets"]}
    require(set(required) <= names and all(digest(read(name)) == sha for name, sha in required.items()),
            "kit does not match reviewed assets")
    banned = release.layout.withheld(read)
    for name in names:
        release.layout.eligible(name, read(name), banned)
    with ZipFile(BytesIO(read("dist/" + release.VSIX))) as z:
        require(z.read("extension/LICENSE.txt") == read(EXT), "missing VSIX helper license")
    require(not any(Path(n).name.lower() in {"ff.c", "ff.h", "lfs.c", "lfs.h", "lfs_util.c", "lfs_util.h",
                                             "msedgewebview2.exe", "code.exe", "qemu-system-arm.exe", "rustc.exe"}
                    for n in names), "unexpected upstream payload")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, help="repeat byte comparisons with local packages and tool caches")
    parser.add_argument("--save", action="store_true", help="create a fresh local record")
    parser.add_argument("--require-public", action="store_true", help="fail when rights are unresolved")
    opts = parser.parse_args()
    require(not opts.save or opts.tools, "live comparisons required")
    row = (dict(**base(), assets=notices(opts.tools, index())) if opts.tools
           else json.loads(RECORD.read_bytes()))
    check(row)
    if opts.save:
        with RECORD.open("x", encoding="utf8", newline="\n") as f:
            json.dump(row, f, sort_keys=True, separators=(",", ":"))
            f.write("\n")
    else:
        require(row == json.loads(RECORD.read_bytes()), "updated assets need a reviewed record")
    print("PASS", "live archive comparisons" if opts.tools else "saved inventory",
          "63 crates, 133 notices, 5 WebView2 files. MIT checked. Publication awaits approval.")
    if opts.require_public:
        raise SystemExit("HOLD. Awaiting " + ", ".join(row["blockers"]))


if __name__ == "__main__":
    main()
