"""Compose the self-contained SDK subset. The installed CLI consumes this map offline.
Only original, locally cached crates with Cargo.lock checksums are included.
"""
import argparse
import json
import os
from collections import defaultdict
from hashlib import sha256
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import kit_layout as policy

MANIFEST = "project-sdk.json"
CONFIG = ".cargo/config.toml"
CONFIG_TEXT = b'''# Only the unmodified archives approved by this SDK's Cargo.lock.
[source.crates-io]
replace-with = "ssrtos-locked"

[source.ssrtos-locked]
local-registry = "registry"

[net]
offline = true
'''
ROOT_FILES = {"LICENSE", "THIRD_PARTY.md", "Cargo.toml", "Cargo.lock", "docs/DEPENDENCIES.md",
              "docs/dependencies.json", "docs/withheld.json", "docs/API_INDEX.md", "docs/USB.md", "docs/API.md",
              "tests/host/media/ffconf.h", "tests/host/media/integer.h",
              "scripts/env.ps1", "dist/ss.exe", "dist/ss-verify.exe", CONFIG}
DIRS = ("app/", "core/", "comm/", "arch/", "driver/", "dynamic/", "kernel/", "multicore/",
        "service/", "platform/", "proof/", "sdk/", "examples/", "community/storage/", "tools/cli/", "tools/config/",
        "tools/verify/", "tools/profiles/", "tools/port/", "tools/stm32/", "tests/simulation/include/",
        "docs/licenses/", "notices/", "registry/")
REQUIRED = ROOT_FILES | {"examples/minimal/system.toml", "examples/protected_app/system.toml",
    "tests/hardware/runner.py", "tools/stm32/main.py", "arch/arm/entry.S", "proof/lean-toolchain",
    "proof/lake-manifest.json", "kernel/src/lib.rs", "tools/profiles/protected-v1.toml",
    "platform/stm32/vendor.toml", "sdk/c/include/ss_driver.h", "sdk/rust/src/lib.rs",
    "tools/cli/src/main.rs", "tools/config/src/lib.rs", "tools/verify/src/main.rs",
    "notices/rust/licenses/MIT.txt", "notices/rust/COPYRIGHT-library.html"}
require = policy.require


def selected(path):
    return (path in ROOT_FILES or path.startswith(DIRS)
            or path.startswith("tests/hardware/") and path.count("/")==2 and path.endswith(".py"))


def digest(data):
    return sha256(data).hexdigest()


def address(name):
    name = name.lower()
    if len(name) < 3:
        return str(len(name)) + "/" + name
    if len(name) == 3:
        return "3/" + name[0] + "/" + name
    return name[:2] + "/" + name[2:4] + "/" + name


def locked(body):
    entries = {}
    for row in tomllib.loads(body.decode())["package"]:
        if "source" not in row:
            continue
        name, version, checksum = row["name"], row["version"], row["checksum"]
        require(row["source"]=="registry+https://github.com/rust-lang/crates.io-index"
                and re.fullmatch("[A-Za-z0-9_-]+",name) and re.fullmatch(r"[\w+.-]+",version)
                and re.fullmatch("[a-f0-9]{64}",checksum) and (name,version) not in entries,
                "unreviewed Cargo dependency")
        entries[name,version] = checksum
    require(entries, "no locked registry dependencies")
    return entries


def archive(key):
    return "registry/" + "-".join(key) + ".crate"


def index(name):
    return "registry/index/" + address(name)


def registry(body):
    home = Path(os.environ.get("CARGO_HOME", Path.home()/".cargo"))/"registry"
    entries = locked(body)
    result = {CONFIG: CONFIG_TEXT}
    lines = defaultdict(list)
    for key,checksum in sorted(entries.items()):
        name, version = key
        leaf = archive(key)
        found = False
        for candidate in sorted((home/"cache").glob("*/"+PurePosixPath(leaf).name)):
            if not candidate.is_file() or candidate.is_symlink():
                continue
            data = candidate.read_bytes()
            if digest(data) != checksum:
                continue
            folder = home/"index"/candidate.parent.name
            for upstream,sep in [(folder/".cache"/address(name),b"\0"),(folder/address(name),b"\n")]:
                if not upstream.is_file():
                    continue
                for line in upstream.read_bytes().split(sep):
                    if line.startswith(b"{") and line.endswith(b"}"):
                        row = json.loads(line)
                        if (row.get("name"),row.get("vers"),row.get("cksum")) == (name, version, checksum):
                            lines[index(name)].append(line)
                            result[leaf]=data
                            found=True
                            break
                if found:
                    break
            if found:
                break
        require(found,"missing locked Cargo archive or local index for "+leaf+". Run cargo fetch --locked first")
    result.update({k:b"\n".join(rows)+b"\n" for k,rows in lines.items()})
    check_registry(set(result),lambda n: body if n=="Cargo.lock" else result[n])
    return result


def check_registry(names,read):
    require(read(CONFIG)==CONFIG_TEXT,"unexpected offline Cargo configuration")
    dependencies = locked(read("Cargo.lock"))
    expected = set()
    for (name,version),checksum in dependencies.items():
        path = archive((name,version))
        require(path in names and digest(read(path))==checksum,"incorrect archive " + path)
        expected.update((path,index(name)))
    require(expected=={n for n in names if n.startswith("registry/")},"unexpected Cargo registry members")
    seen = {}
    for filename in sorted(n for n in expected if n.startswith("registry/index/")):
        for line in read(filename).splitlines():
            item = json.loads(line)
            key=(item["name"],item["vers"])
            require(filename==index(item["name"]) and key not in seen and "deps" in item,
                    "invalid local dependency index")
            seen[key] = item["cksum"]
    require(seen==dependencies,"local dependency resolution differs from lock")


def snapshot(files,origin,version,release):
    names = {key for key in files if selected(key)}
    require(REQUIRED <= names,"incomplete embedded SDK "+str(sorted(REQUIRED-names)))
    require(len({n.casefold() for n in names})==len(names),"ambiguous snapshot name")
    check_registry(names,files.__getitem__)
    policy.notice_sources(names, files.__getitem__)
    return (json.dumps({"schema":1,"version":version,"release":release,"origin":origin,
        "files":{name:digest(files[name]) for name in sorted(names)}},sort_keys=True,
        ensure_ascii=True,separators=(",",":"))+"\n").encode()


def prepare(files,origin):
    files.update(registry(files["Cargo.lock"]))
    metadata=json.loads(files["website/release.json"])
    version=tomllib.loads(files["Cargo.toml"].decode())["workspace"]["package"]["version"]
    require(metadata["components"]==version,"SDK and distribution versions disagree")
    files[MANIFEST]=snapshot(files,origin,version,metadata["tag"])


def verify(names,read,origin):
    metadata = json.loads(read("website/release.json"))
    files = {k:read(k) for k in names if selected(k)}
    require(read(MANIFEST)==snapshot(files,origin,metadata["components"],metadata["tag"]),
            "project SDK manifest does not match selected files")


def notices(files):
    # For a development checkout, extract only actual notices, never expand
    # a crate into the workspace or run untrusted build scripts.
    from io import BytesIO
    for key in locked(files["Cargo.lock"]):
        with tarfile.open(fileobj=BytesIO(files[archive(key)]),mode="r:gz") as stream:
            for item in stream.getmembers():
                if item.isfile() and item.name.count("/")==1 and re.fullmatch(
                        r"(?i)(?:LICEN[CS]E|UNLICENSE|COPYING|NOTICE|COPYRIGHT)(?:-[\w-]+)?(?:\.txt)?",
                        PurePosixPath(item.name).name):
                    require(item.name.split("/")[0]=="-".join(key),"unexpected license root")
                    files["notices/cargo/"+item.name]=stream.extractfile(item).read()
    files["notices/cargo/void-1.0.2/LICENSE-MIT"]=files["docs/licenses/void-1.0.2/LICENSE-MIT"]
    rust=Path(subprocess.check_output(["rustc","--print","sysroot"],text=True).strip())/"share/doc/rust"
    for f in [rust/"COPYRIGHT-library.html",*sorted((rust/"licenses").glob("*.txt"))]:
        files["notices/rust/"+f.relative_to(rust).as_posix()]=f.read_bytes()


def development(out,cli):
    require(not out.exists(),"new folder required")
    # A checkout has no distribution manifest. Use the tracked source set
    # and retain local edits in the private export, without claiming release status.
    checkout = (ROOT/".git").exists()
    if checkout:
        paths=subprocess.check_output(["git","ls-files","-z","--cached","--others","--exclude-standard"],cwd=ROOT)
        names=[n.decode("utf8") for n in paths.split(b"\0") if n]
    else:
        receipt=json.loads((ROOT/"_release/manifest.json").read_bytes())
        require(receipt["schema"]=="ssrtos-subset-1" and receipt["role"]=="sdk","not a standalone source SDK")
        names=receipt["files"]
    files={}
    for name in names:
        if not selected(name) or name.startswith("dist/"):
            continue
        if name.startswith(("registry/","notices/")) or name==CONFIG:
            if checkout:
                continue
        else:
            policy.source_name(name)
        path=ROOT/name
        require(path.resolve()==path and path.is_file() and path.resolve().is_relative_to(ROOT),
                "source missing or redirected "+name)
        files[name]=path.read_bytes()
        if not checkout and (name.startswith(("registry/","notices/")) or name==CONFIG):
            require(digest(files[name])==names[name]["sha256"],"source SDK dependency changed")
    banned=policy.withheld(files.__getitem__)
    for k,b in files.items():
        policy.eligible(k,b,banned)
    if checkout:
        files.update(registry(files["Cargo.lock"]))
        notices(files)
    for exe in ("ss","ss-verify"):
        key=exe+cli.suffix
        files["dist/"+key]=cli.with_name(key).read_bytes()
    version=tomllib.loads(files["Cargo.toml"].decode())["workspace"]["package"]["version"]
    files[MANIFEST]=snapshot(files,"checkout",version,"development")
    out.mkdir()
    for name,data in files.items():
        target=out/name
        target.parent.mkdir(exist_ok=True,parents=True)
        with target.open("xb") as fp:
            fp.write(data)
    print("PASS private checkout snapshot",len(files),"files",sum(map(len,files.values())),"bytes")


if __name__=="__main__":
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--cli",type=Path,required=True,help="matching development ss binary")
    parser.add_argument("--out",type=Path,required=True,help="new private directory")
    args=parser.parse_args()
    development(args.out.resolve(),args.cli.resolve(strict=True))
