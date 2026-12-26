"""File policy shared by the source snapshot, portable ZIP and installed SDK."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import PurePosixPath
import re
import tomllib
from zipfile import ZipFile

# Reject newly tracked artefacts by default. A new public source type should
# be added to its own root after review, without allowing arbitrary work files.
TOP = {"LICENSE", "THIRD_PARTY.md", "Cargo.toml", "Cargo.lock", "README.md", "CONTRIBUTING.md", ".gitignore", ".gitattributes"}
# Only the reviewed release workflow and the static site sources go into SDK archives.
TOP.update({".github/workflows/website.yml", "CHANGELOG.md", "README.en.md"})
# Offline selector template. Include no other arbitrary HTML in scripts.
TOP.add("scripts/stm32_modes.html")
# Reviewed C fragments for the physical fixtures. Do not allow arbitrary includes.
TOP.update({"tests/alpha/sector7/cleanup.inc", "tests/alpha/sector7/trace.inc"})
TOP.update({"tests/alpha/can/duplex.inc", "tests/alpha/links/usart3.inc", "tests/alpha/vcp/emit.inc"})
TOP.update("website/" + name for name in (
    "README.md", "app.js", "binding.py", "build.py", "check.cjs", "check.py", "layout.py",
    "mark.svg", "pages.py", "preview.py", "release.json", "requirements.en.txt", "silicon.py", "site_data.py",
    "style.css", "theme.js"))
RUST = {".rs", ".toml"}
PROJECT = {".c", ".h", ".md"} | RUST
TYPES = {
    **{root: RUST for root in ("app", "comm", "core", "driver", "dynamic", "kernel",
                              "multicore", "service")},
    "arch": RUST | {".S", ".in"}, "platform": RUST | {".ld", ".S"},
    "community": PROJECT, "examples": PROJECT, "sdk": PROJECT | {".json"},
    "proof": {".lean", ".toml", ".json"}, "scripts": {".ps1", ".py", ".txt"},
    "docs": {".md", ".html", ".json", ".png"},
    "tests": PROJECT | {".csv", ".json", ".py", ".lean", ".cjs", ".ioc", ".svd",
                         ".ld", ".S", ".txt", ".lock", ".in"},
    "tools": RUST | {".md", ".in", ".py", ".ts", ".cjs", ".cs", ".css", ".html",
                     ".manifest", ".txt", ".json", ".png"},
}
EXCLUDED = {"node_modules", "__pycache__", "target", "dist", "out", "venv", "logs", "log",
            "cache", "private", "tmp", "temp", "raw"}
# No personal home directories or named local tool caches. Do not print the
# matched bytes. Documentation may use generic example or tool installation paths.
HOME = re.compile(rb"(?i)(?:[a-z]:[\\/]+(?:users|documents and settings)[\\/]+|"
                  rb"/(?:home|Users)/|SSRTOS-Cache[\\/]+(?:tmp|night-[\w.-]+)[\\/]+)")
VSIX_ASSETS = {
    "[Content_Types].xml", "extension.vsixmanifest", "extension/package.json",
    "extension/LICENSE.txt", "extension/README.md", "extension/media/logo.png",
    "extension/out/extension.js", "extension/out/api.json", "extension/out/web/index.html",
    "extension/out/web/studio.css", "extension/out/web/studio.js", "extension/out/driver.schema.json",
    "extension/out/hardware.schema.json", "extension/out/system.schema.json",
    "extension/snippets/ssrtos.json", "extension/syntaxes/ssrtos.tmLanguage.json",
    "extension/language-configuration.json",
}


def require(condition, why):
    if not condition:
        raise ValueError(why)


def public_data(name, data):
    require(not HOME.search(data) and (b"\0" not in data or not HOME.search(data.replace(b"\0", b""))),
            "private path in " + name)


MIT_DIGEST = "5ca875e056fe70e8fbd1651fca8b884e62f8e9e21cbf3da0664fce0437ef817e"
WITHHELD = "docs/withheld.json"
WITHHELD_DIGEST = "2d350ecae686c421ed93c7a718ac2a4537dc3b7d336c84dc9a30ca14db5bf312"
EXTENSION_SEPARATOR = b"\nThird-party notice for esbuild 0.25.12 generated bundle helpers\n\n"
BUNDLER = "docs/licenses/esbuild-0.25.12/LICENSE"
BUNDLER_DIGEST = "b40ec5baec7bb34fa5b1c09521fa3cd52d5fad7adafed74932a2010d3612a681"


def withheld(read):
    body = read(WITHHELD)
    require(sha256(body).hexdigest() == WITHHELD_DIGEST, "unreviewed exclusion list")
    return set(json.loads(body)["files"].values())


def eligible(name, body, banned):
    path = name.lower()
    require(not path.startswith("community/tmp102/") and
            PurePosixPath(path).stem not in {"max6675", "tmp102"} and
            sha256(body).hexdigest() not in banned, "withheld component " + name)
    if path.endswith(".toml"):
        require(not re.search(rb"""(?i)\blicen[cs]e\s*=\s*['"](?:NOASSERTION|UNLICENSED|NONE|UNKNOWN|)['"]""", body),
                "unresolved license in " + name)


def license_texts(read):
    license_text = read("LICENSE")
    require(sha256(license_text).hexdigest() == MIT_DIGEST, "missing or altered original MIT license")
    require(b"third-party" in read("THIRD_PARTY.md").lower(), "third-party notice missing")
    require(sha256(read(BUNDLER)).hexdigest() == BUNDLER_DIGEST and
            read("tools/vscode/LICENSE.txt") == license_text + EXTENSION_SEPARATOR + read(BUNDLER),
            "extension needs original MIT and upstream notice")


def source_name(name):
    if name in TOP or name == "proof/lean-toolchain":
        return
    path = PurePosixPath(name)
    require(len(path.parts) > 1 and not any(
        part.startswith(".") or part.casefold() in EXCLUDED for part in path.parts),
        "unsupported source path " + name)
    if name.startswith("docs/licenses/") and path.name in {"LICENSE", "LICENSE-MIT"}:
        return
    local_record = path.suffix in {".json", ".csv", ".toml", ".txt", ".md"} and re.search(
        r"(?i)(?:^|[._-])(?:private|local|log|credentials)(?:[._-]|$)", path.name)
    require(path.suffix in TYPES.get(path.parts[0], ()) and not local_record,
        "unreviewed source file " + name)


def notice_sources(names, read):
    packages = tomllib.loads(read("Cargo.lock").decode("utf-8"))["package"]
    locked = {f"{pkg['name']}-{pkg['version']}" for pkg in packages if "source" in pkg}
    disclosed = set()
    for name in names:
        if name.startswith("notices/cargo/"):
            match = re.fullmatch(r"notices/cargo/([^/]+)/(?:LICEN[CS]E|UNLICENSE|COPYING|NOTICE|COPYRIGHT)"
                                 r"(?:-[\w-]+)?(?:\.txt)?", name, re.I)
            require(match, "unexpected Cargo notice " + name)
            disclosed.add(match[1])
        elif name.startswith("notices/rust/"):
            require(name == "notices/rust/COPYRIGHT-library.html"
                    or re.fullmatch(r"notices/rust/licenses/[\w.+-]+\.txt", name),
                    "unexpected Rust notice " + name)
        elif name.startswith("notices/"):
            raise ValueError("unexpected notice " + name)
    require(disclosed == locked and locked, "Cargo notices differ from lockfile " + str(sorted(locked ^ disclosed)))


def extension(data, version, read):
    with ZipFile(BytesIO(data)) as vsix:
        require(len(vsix.infolist()) == len(VSIX_ASSETS) and set(vsix.namelist()) == VSIX_ASSETS,
                "unexpected VSIX file set")
        for entry in vsix.infolist():
            name = entry.filename
            require(0 < entry.file_size <= 8 * 2**20, "invalid VSIX asset size " + name)
            body = vsix.read(entry)
            public_data(name, body)
            if name.startswith("extension/out/web/"):
                source = "dist/" + name.removeprefix("extension/out/")
            elif name.endswith(".schema.json"):
                source = "sdk/schema/" + PurePosixPath(name).name
            elif name.startswith("extension/") and not name.startswith("extension/out/"):
                source = "tools/vscode/" + name.removeprefix("extension/")
            else:
                continue
            require(body == read(source), "changed VSIX asset " + name)
        package = json.loads(vsix.read("extension/package.json"))
        require(package["version"] == version and package.get("license") == "MIT",
                "VSIX and SDK version or license mismatch")


def check_build_paths(name, data, *directories):
    # Check UTF-8 and UTF-16LE strings in local output before packaging.
    def normalized(raw):
        return raw.lower().replace(b"\\", b"/")

    body = normalized(data)
    for directory in directories:
        prefix = directory.resolve().as_posix() + "/"
        for encoding in ("utf-8", "utf-16-le"):
            require(normalized(prefix.encode(encoding)) not in body, "host build directory in " + name)


def windows_x64(name, data):
    offset = int.from_bytes(data[60:64], "little")
    require(data.startswith(b"MZ") and offset >= 64 and data[offset:offset + 6] == b"PE\0\0\x64\x86",
            "expected Windows x64 PE " + name)
