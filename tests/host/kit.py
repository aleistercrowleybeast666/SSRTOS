"""Exercise packaging invariants on temporary synthetic kit files only."""
from io import BytesIO
import json
import runpy
from pathlib import Path
from unittest.mock import patch
import tempfile
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"scripts"))
import release


def reject(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("incorrect kit accepted")


def extension(files, *, extra=None, changed=None):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for name in sorted(release.layout.VSIX_ASSETS):
            if name.startswith("extension/out/web/"):
                content = files["dist/" + name.removeprefix("extension/out/")]
            elif name.endswith(".schema.json"):
                content = files["sdk/schema/" + Path(name).name]
            elif name.startswith("extension/") and not name.startswith("extension/out/"):
                source = "tools/vscode/" + name.removeprefix("extension/")
                content = files.setdefault(source, name.encode())
            else:
                content = b"fixture"
            archive.writestr(name, b"changed" if changed == name else content)
        if extra:
            archive.writestr(extra, b"unexpected")
    return data.getvalue()


def synthetic():
    files = {name: name.encode() for name in release.REQUIRED}
    mock=b"fixture mock package"
    checksum=release.digest(mock)
    files["Cargo.lock"] = f'[[package]]\nname="mock"\nversion="1"\nsource="registry+https://github.com/rust-lang/crates.io-index"\nchecksum="{checksum}"\n'.encode()
    files["registry/mock-1.crate"]=mock
    files["registry/index/mo/ck/mock"]=json.dumps({"name":"mock","vers":"1","cksum":checksum,"deps":[]}).encode()+b"\n"
    files[release.sdk.CONFIG]=release.sdk.CONFIG_TEXT
    files["website/release.json"]=json.dumps({"components":release.VERSION,"tag":"fixture"}).encode()
    files["notices/cargo/mock-1/LICENSE"] = b"fixture"
    for name in ("LICENSE", "THIRD_PARTY.md", release.layout.WITHHELD, release.layout.BUNDLER, "tools/vscode/LICENSE.txt"):
        files[name] = (release.ROOT / name).read_bytes()
    files["tools/vscode/package.json"] = json.dumps({"version": release.VERSION, "license": "MIT"}).encode()
    # Header fixtures exercise the architecture discriminator, never executed.
    for name in release.BINARIES + ("SSStudio.exe", "WebView2Loader.dll"):
        files["dist/" + name] = b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0\x64\x86"
    files["dist/" + release.VSIX] = extension(files)
    files[release.sdk.MANIFEST]=release.sdk.snapshot(files,"1"*40,release.VERSION,"fixture")
    return files


def reject_snapshot():
    for item in (b"120000 blob abcd 6\tscripts/link.py", b"160000 commit abcd -\ttools/external",
                 b"100644 blob abcd 4\ttests/private/x.json"):
        with patch.object(release, "git", return_value=item + b"\x00"):
            try:
                release.source_snapshot("HEAD")
            except ValueError as error:
                if "missing SDK sources" in str(error):
                    raise AssertionError("failed to reject unsupported Git object") from error
            else:
                raise AssertionError("unsupported Git object accepted")


def check_contents(path, revision, files):
    def check(candidate):
        release.write_archive(path, revision, candidate)
        release.verify(path)

    for item in ("registry/mock-1.crate", "registry/index/mo/ck/mock", "registry/unused.crate",
                 ".cargo/config.toml", "project-sdk.json", "platform/stm32/vendor.toml"):
        reject(lambda: check(files | {item:b"changed"}))
    # Even a self-consistent replacement manifest cannot silently expand the kit.
    for name in ("dist/gdb.exe", "scripts/other.exe", "scripts/.venv/python.py", "tools/studio/out/local.js",
                 "tools/private/file.rs", "tests/raw/photo.json", "tests/logs/runner.json", "docs/local.json",
                 "examples/demo/.lake/blob.lean", "docs/trace.log", "notices/extra.txt", "notices/cargo/mock-1/tool.exe"):
        reject(lambda: check(files | {name: b"unused"}))
    for name in ("community/tmp102/drivers/tmp102/tmp102.c", "examples/driver/max6675.c", "community/TMP102/data.md"):
        reject(lambda: check(files | {name: b"fixture"}))
    reject(lambda: check(files | {"examples/fake/driver.toml": b'license = "NOASSERTION"'}))
    reject(lambda: check(files | {"LICENSE": files["LICENSE"] + b"extra restrictions"}))
    reject(lambda: check(files | {"docs/withheld.json": b"{}"}))
    for name in ("LICENSE", "THIRD_PARTY.md", "examples/driver/echo.c", "tests/acceptance/dma_model.rs",
                 "examples/stepped_io/console.rs", "examples/protected_records/records.h",
                 "scripts/port_static/source.py", "tests/assurance/results/examples.json",
                 "tests/acceptance/ledger.json", "tests/hardware/stand/lock_recovery/system.toml",
                 "notices/cargo/mock-1/LICENSE", "dist/WebView2-NOTICE.txt"):
        reject(lambda: check({k: v for k, v in files.items() if k != name}))
    hidden = "C:" + "/Users" + "/localname/not-for-release"
    reject(lambda: check(files | {"docs/disclosure.md": hidden.encode()}))
    reject(lambda: check(files | {"dist/ss.exe": files["dist/ss.exe"] + hidden.encode("utf-16-le")}))
    reject(lambda: check(files | {"dist/ss.exe": b"wrong architecture"}))
    reject(lambda: check(files | {"dist/" + release.VSIX: extension(files, extra="extension/tool.exe")}))
    reject(lambda: check(files | {"dist/" + release.VSIX: extension(files, changed="extension/out/web/studio.css")}))
    reject(lambda: check(files | {"dist/" + release.VSIX: extension(files, changed="extension/LICENSE.txt")}))
    reject(lambda: check(files | {"dist/" + release.VSIX: extension(files, changed="extension/out/system.schema.json")}))


def check_scope():
    check = runpy.run_path(str(release.ROOT / "scripts/check-release.py"))["check_protected"]
    output = dict(mode="Protected", status="PROTECTED", image="IMAGE_CONSISTENT",
                  lean_theorems=3, simulation="RESULT 0 FAULTS 4")
    proof = dict(scope="artifact", status="PASS", scopes=dict(artifact="PASS", platform="UNKNOWN"))
    checked = dict(output, simulation=True, verification=proof, impact=dict(mandatory_checks=["test"]),
                   bin_sha256="a" * 64, elf_sha256="b" * 64)
    linked = dict(mode="Protected", outcome=output["image"], simulation=True,
                  bin_sha256=checked["bin_sha256"], elf_sha256=checked["elf_sha256"])
    check(output, checked, linked, True)
    mutations = [
        (dict(output, simulation="RESULT 0 FAULTS 0"), checked, linked),
        (output, dict(checked, verification=dict(proof, scope="project")), linked),
        (output, dict(checked, verification=dict(proof, status="UNKNOWN")), linked),
        (output, dict(checked, lean_theorems=0), linked),
        (output, dict(checked, impact=dict(mandatory_checks=[])), linked),
        (output, checked, dict(linked, mode="Standard")),
        (output, checked, dict(linked, bin_sha256="c" * 64)),
        (output, checked, dict(linked, simulation=False)),
    ]
    for generated, result, independent in mutations:
        try:
            check(generated, result, independent, True)
        except RuntimeError:
            continue
        raise AssertionError("inconsistent Protected result accepted")


def check():
    if not __debug__:
        raise SystemExit("enable Python assertions")
    reject_snapshot()
    check_scope()
    for encoding in ("utf-8", "utf-16-le"):
        directory = release.ROOT / "套件 SDK"
        leak = str(directory / "tools" / "cli").encode(encoding)
        reject(lambda: release.layout.check_build_paths("ss.exe", leak, directory))
    for name in ("../src", "dist/../src", "dist/./src", "/etc/file", "dist//file",
                 "C:/tool", r"folder\a", "nul.txt", "foo/bar.", "foo/con",
                 "tools/.ss/temp", "dist/node_modules/name"):
        reject(lambda: release.validate_name(name))
    release.validate_name("tools/Examples and tests/README.md")
    for fragment in ("can/duplex.inc", "links/usart3.inc", "vcp/emit.inc"):
        release.layout.source_name("tests/alpha/" + fragment)
    reject(lambda: release.layout.source_name("tests/alpha/can/unreviewed.inc"))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        archive = path/"test.zip"
        revision = "1"*40
        files = synthetic()
        board = {"STM32/example/firmware.elf": b"test", "sha256.json": b"{}"}
        for root in ("..", "a/b", "/x", "con"):
            reject(lambda: release.write_zip(archive, root, board))
        reject(lambda: release.write_zip(archive, "boards", board | {"SHA256.json": b""}))
        reject(lambda: release.write_zip(archive, "boards", {"x/../other": b""}))
        release.write_zip(archive, "boards", board)
        first = archive.read_bytes()
        release.write_zip(archive, "boards", dict(reversed(list(board.items()))))
        assert archive.read_bytes() == first
        with ZipFile(archive) as package:
            for member in package.infolist():
                assert member.date_time == (1980, 1, 1, 0, 0, 0)
                assert package.read(member) == board[member.filename.removeprefix("boards/")]
        check_contents(archive, revision, files)
        reject(lambda: release.write_archive(archive, revision, {}))
        reject(lambda: release.write_archive(archive, revision, files | {"MANIFEST.json": b""}))
        reject(lambda: release.write_archive(archive, revision, files | {"readme.md": b""}))
        release.write_archive(archive, revision, files)
        before = archive.read_bytes()
        record = release.verify(archive, unpack=path/"解压 SDK")
        assert record["git"] == revision and record["modes"] == ["Standard","Protected"]
        for name, data in files.items():
            assert (path/"解压 SDK"/name).read_bytes() == data
        assert release.check_installed(path / "解压 SDK") == record
        (path / "解压 SDK" / "README.md").write_bytes(b"changed")
        reject(lambda: release.check_installed(path / "解压 SDK"))
        reject(lambda: release.verify(archive, expected="0"*64))
        release.write_archive(archive, revision, dict(reversed(list(files.items()))))
        assert archive.read_bytes() == before
        with ZipFile(archive, "a") as package:
            package.writestr(release.BASENAME+"/unexpected.log", "not indexed")
        reject(lambda: release.verify(archive))
    print("PASS synthetic SDK file policy, notices, PE and VSIX, Protected scope, relocation and reproducibility")


if __name__ == "__main__":
    check()
