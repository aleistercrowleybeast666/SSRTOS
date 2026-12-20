"""Exercise packaging invariants on temporary synthetic kit files only."""
from pathlib import Path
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


def check():
    for name in ("../src", "dist/../src", "dist/./src", "/etc/file", "dist//file",
                 "C:/tool", r"folder\a", "nul.txt", "foo/bar.", "foo/con",
                 "tools/.ss/temp", "dist/node_modules/name"):
        reject(lambda: release.validate_name(name))
    release.validate_name("tools/Examples and tests/README.md")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        archive = path/"test.zip"
        revision = "1"*40
        files = {name:name.encode() for name in release.REQUIRED}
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
        reject(lambda: release.write_archive(archive, revision, {}))
        reject(lambda: release.write_archive(archive, revision, files | {"MANIFEST.json": b""}))
        reject(lambda: release.write_archive(archive, revision, files | {"readme.md": b""}))
        release.write_archive(archive, revision, files)
        before = archive.read_bytes()
        record = release.verify(archive, unpack=path/"解压 SDK")
        assert record["git"] == revision and record["modes"] == ["Standard","Protected"]
        for name, data in files.items():
            assert (path/"解压 SDK"/name).read_bytes() == data
        reject(lambda: release.verify(archive, expected="0"*64))
        release.write_archive(archive, revision, dict(reversed(list(files.items()))))
        assert archive.read_bytes() == before
        with ZipFile(archive, "a") as package:
            package.writestr(release.BASENAME+"/unexpected.log", "not indexed")
        reject(lambda: release.verify(archive))
    print("PASS kit paths, file set, checksums, relocation and fixed-input reproducibility")


if __name__ == "__main__":
    check()
