"""Pin selected Windows build tools and compare shipped bytes without installing/executing archives."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tomllib
import zipfile
import alpha_support as c
from alpha_support import require

SAVED = c.RECORDS / "origins.json"
OLD = c.ROOT / "tests/acceptance/validation/tools-current.json"
HOST = "x86_64-pc-windows-gnu"
ARM = "arm-gnu-toolchain-14.3.rel1-mingw-w64-i686-arm-none-eabi.zip"
LLVM = "llvm-mingw-20261215-ucrt-x86_64.zip"
LEAN = "lean-4.19.0-windows.tar.zst"
RUST = "https://static.rust-lang.org/dist/channel-rust-1.90.0.toml"
MANIFEST = "489c19f20d331765ab2835661eb546de90f6446a107a8db83045e7371e45cae2"
FIXED = {
    ARM: ("https://developer.arm.com/-/media/Files/downloads/gnu/14.3.rel1/binrel/" + ARM + ".sha256asc",
          "836ebe51fd71b6542dd7884c8fb2011192464b16c28e4b38fddc9350daba5ee8"),
    LLVM: ("https://api.github.com/repos/mstorsjo/llvm-mingw/releases/tags/20261215",
           "3a8a99a53ba23f48e8f9c41214e3170a97aeb1b0b7d9dd2eb4e2c514669a2797"),
    LEAN: ("https://api.github.com/repos/leanprover/lean4/releases/tags/v4.19.0",
           "cf2eab6eb2a688d07bacdfa7fb60751d93f959aca04865ee5656523f6e885c8b"),
}
RUST_FILES = {
    "rustc-1.90.0-" + HOST + ".tar.xz": "925e67ef4684861eb301d123a45292a63a0afba49060b60e3264f73c7f9cc1ec",
    "cargo-1.90.0-" + HOST + ".tar.xz": "b7806005e41b7733b1f4ec9111b43c2590e1535a7713644660346161cdc71c46",
    "rust-std-1.90.0-thumbv7em-none-eabihf.tar.xz":
        "03dad7d86b0d0764622671cbd4aebc9d1c046c49dc20689a0a01fcd9d19a8dd3",
}


def sha(stream):
    with stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compare(package, base, members):
    """No extraction. Archive names never determine a local path."""
    actual = {n: sha((base / n).open("rb")) for n in members}
    found = {}

    def check(key, reader):
        for n in members:
            if key == n or key.endswith("/" + n):
                require(n not in found, "duplicate entry " + n)
                found[n] = sha(reader())
                require(found[n] == actual[n], "different installed file " + n)

    if package.suffix == ".zip":
        with zipfile.ZipFile(package) as z:
            for item in z.infolist():
                check(item.filename, lambda: z.open(item))
    else:
        with tarfile.open(package, "r|*") as t:
            for item in t:
                if item.isfile():
                    check(item.name, lambda: t.extractfile(item))
    require(found == actual, "missing members " + str(set(members) - found.keys()))
    return actual


def tools():
    out = {}
    for name, old in c.read(OLD)["executables"].items():
        if name in ("rustc", "cargo"):
            path = Path(subprocess.check_output(["rustup", "which", name], text=True).strip())
        elif name in ("ss", "ss-verify"):
            path = c.ROOT / "target/debug" / (name + ".exe")
        else:
            path = Path(shutil.which(name))
        digest = sha(path.open("rb"))
        if name in ("ss", "ss-verify"):
            version = tomllib.loads((c.ROOT / "Cargo.toml").read_text("utf8"))["workspace"]["package"]["version"]
            version += " (development)"
        else:
            require(digest == old["sha256"], "different tool " + name)
            version = old["version"]
        out[name] = dict(sha256=digest, bytes=path.stat().st_size, version=version)
    return out


def generate(folder, tool_root):
    snapshot = tools()
    vm = Path(subprocess.check_output(["rustup", "which", "rustc"], text=True).strip()).parents[1]
    checked = {}
    for name, (url, expected) in FIXED.items():
        p = folder / name
        require(sha(p.open("rb")) == expected, "archive digest " + name)
        if name == ARM:
            names = [f"bin/{key}.exe" for key in snapshot if key.startswith("arm-")]
            names += ["bin/arm-none-eabi-nm.exe", "libexec/gcc/arm-none-eabi/14.3.1/cc1.exe"]
            base = Path(shutil.which("arm-none-eabi-gcc")).parents[1]
        elif name == LLVM:
            names = ["bin/" + n for n in ["clang.exe", "clang-23.exe", "llvm-cov.exe",
                                          "llvm-profdata.exe", "libLLVM-23.dll", "libclang-cpp.dll"]]
            base = tool_root / name[:-4]
        else:
            names = ["bin/" + n for n in ["lean.exe", "lake.exe", "libInit_shared.dll", "libLake_shared.dll",
                                          "libleanshared.dll", "libleanshared_1.dll"]]
            base = Path(shutil.which("lean")).parents[1]
        checked[name] = dict(source=url, sha256=expected, upstream_digest=name != LEAN,
                             members=compare(p, base, names))
    manifest = folder / "channel-rust-1.90.0.toml"
    require(sha(manifest.open("rb")) == MANIFEST, "Rust channel manifest")
    packages = tomllib.loads(manifest.read_text("utf8"))["pkg"]
    for pkg, target in (("rustc", HOST), ("cargo", HOST), ("rust-std", "thumbv7em-none-eabihf")):
        record = packages[pkg]["target"][target]
        key = record["xz_url"].split("/")[-1]
        p = folder / key
        require(record["xz_url"].startswith("https://static.rust-lang.org/dist/2025-09-18/")
                and sha(p.open("rb")) == record["xz_hash"] == RUST_FILES[key], "Rust package digest")
        if pkg == "rust-std":
            names = sorted(f.relative_to(vm).as_posix() for f in (vm / "lib/rustlib" / target / "lib").glob("*.rlib"))
        else:
            names = ["bin/" + pkg + ".exe"]
            if pkg == "rustc":
                names += sorted("bin/" + f.name for f in (vm / "bin").glob("rustc_driver*.dll"))
        checked[key] = dict(source=record["xz_url"], sha256=record["xz_hash"], upstream_digest=True,
                            members=compare(p, vm, names))
    return dict(schema="ssrtos-origin-1", sdk=c.identity(c.lineage.current()), prior=c.digest(OLD),
                rust_channel=dict(url=RUST, sha256=MANIFEST), executables=snapshot, packages=checked)


def check(data, *, fresh=False):
    sdk = c.lineage.current() if fresh else c.lineage.campaign()
    require(data["schema"] == "ssrtos-origin-1" and data["prior"] == c.digest(OLD)
            and data["sdk"] == c.identity(sdk) and data["rust_channel"] == dict(url=RUST, sha256=MANIFEST)
            and set(data["packages"]) == set(FIXED) | set(RUST_FILES), "origin population")
    before, after = c.read(OLD)["executables"], data["executables"]
    require(before.keys() == after.keys() and len(after) == 17
            and {n for n in after if before[n] != after[n]} == {"ss", "ss-verify"}
            and all(c.replay.digest(v["sha256"]) and v["bytes"] > 0 for v in after.values()), "tool drift")
    counts = {ARM: 7, LLVM: 6, LEAN: 6, **dict(zip(RUST_FILES, [2, 1, 3]))}
    for name, item in data["packages"].items():
        prefix = "https://static.rust-lang.org/dist/2025-09-18/"
        expected = FIXED[name] if name in FIXED else (prefix + name, RUST_FILES[name])
        require((item["source"], item["sha256"]) == expected and item["upstream_digest"] is (name != LEAN)
                and len(item["members"]) == counts[name], "changed archive " + name)
        for member, digest in item["members"].items():
            require(c.replay.digest(digest) and member.startswith(("bin/", "lib/", "libexec/"))
                    and ".." not in member and ":" not in member, "bad member")
            stem = Path(member).stem
            if stem in after:
                require(digest == after[stem]["sha256"], "unbound executable " + stem)
    return sum(counts.values())


def current(*, local=False):
    previous = c.read(SAVED)
    check(previous)
    path = c.RECORDS / "origins32.json"
    delta = c.read(path)
    require(c.digest(path) == "157cb6615ac1268496b1c6665faaa3c344c8acf88dce66682c6c1a0c34b74107"
            and delta["schema"] == "ssrtos-origin-delta-1" and delta["previous"] == c.digest(SAVED)
            and set(delta["rebuilt"]) == {"ss", "ss-verify"}
            and set(previous["executables"]) - set(delta["rebuilt"]) == set(delta["unchanged"]),
            "invalid tool delta")
    snapshot = {**previous["executables"], **delta["rebuilt"]}
    if local:
        require(snapshot == tools(), "local tool bytes changed")
    result = dict(previous, executables=snapshot, sdk=delta["sdk"])
    check(result, fresh=True)
    return result


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--archives", type=Path, help="directory with named archives and Rust channel manifest")
    arg.add_argument("--tools", type=Path, default=Path(os.environ.get("SS_TOOLS", ".")))
    arg.add_argument("--save", type=Path, help="new local output for a fresh package comparison")
    arg.add_argument("--check-installed", action="store_true", help="compare the exact bench executable bytes")
    opts = arg.parse_args()
    require(not opts.save or opts.archives, "save requires fresh checks")
    expected = current(local=opts.check_installed)
    evidence = generate(opts.archives, opts.tools) if opts.archives else expected
    count = check(evidence, fresh=True)
    if opts.save:
        c.write_new(opts.save, evidence)
    else:
        require(expected == evidence, "archive comparison changed")
    print("PASS 15 matching tools, 2 rebuilt, 5 upstream package hashes, 1 local,",
          count, "executables/libraries", "archive files checked" if opts.archives else "archived package evidence",
          "installed tools checked" if opts.check_installed else "recorded tool identities")
