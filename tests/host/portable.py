"""Offline portable bundle round-trip and regression tests, no use of attached boards."""
from copy import deepcopy
import argparse
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import release
from kit_layout import require

build = runpy.run_path(str(ROOT / "scripts/build-portable.py"))


def reject(do):
    try:
        do()
    except (OSError, ValueError):
        return
    raise AssertionError("unexpected success")


def line_endings():
    matches = build["same_member"]
    name = "tests/acceptance/validation/check.json"
    expected = b'{"sample": 7}\n'
    with tempfile.TemporaryDirectory(prefix="ss-portable-eol-") as tmp:
        root = Path(tmp)
        local = root / name
        local.parent.mkdir(parents=True)
        local.write_bytes(expected)
        require(matches(root, name, expected), "lost exact match")
        local.write_bytes(expected.replace(b"\n", b"\r\n"))
        with patch.object(release, "git", side_effect=AssertionError("unexpected Git access")):
            require(not matches(root, name, expected), "installed SDK changed")
            (root / ".git").mkdir()
            require(not matches(root, name, b'{"sample": 8}\n'), "different sample")
            other = local.with_suffix(".py")
            other.write_bytes(local.read_bytes())
            require(not matches(root, name[:-4] + "py", expected), "source text drift")
        with patch.object(release, "git", side_effect=[b"", expected]):
            require(matches(root, name, expected), "lost clean Git checkout")
        with patch.object(release, "git", return_value=b" M input"):
            require(not matches(root, name, expected), "dirty checkout")
        with patch.object(release, "git", side_effect=[b"", b"other\n"]):
            require(not matches(root, name, expected), "different committed evidence")


def controls():
    line_endings()
    source = (ROOT / "docs/acceptance/index.html").read_bytes()
    slot = release.BASENAME + "/docs/acceptance/index.html"
    data = {slot: source}
    rejected = data | {slot: source + source}
    reject(lambda: build["load_report"](rejected))
    reject(lambda: build["load_report"]({slot: b""}))
    reject(lambda: build["same_inputs"](data))
    report = build["load_report"](data)
    archive = build["minimal_bench"]
    samples = archive.review(archive.replay.read(archive.SAVED))
    cards = build["board_cards"](report, samples)
    require(all(text in cards for text in ("142 µs", "108.0625 µs", "113.90625 µs")), "lost precision")
    empty = deepcopy(report)
    empty["boards"][0]["timing"] = None
    require("UNKNOWN" in build["board_cards"](empty, samples), "missing timing became numeric")
    empty["boards"][0]["short"] = "G474"
    reject(lambda: build["board_cards"](empty, samples))
    reject(lambda: build["load_report"]({slot: source.replace(b'"status":"PASS"', b'"status":"unclassified"')}))
    group = {"key": "F05", "status": "FAIL", "criterion": "<tag>"}
    _, detail, n = build["assessment"]([[group], [group | {"key": "P07", "status": "UNKNOWN"}]])
    require(n == 2 and "&lt;tag&gt;" in detail and "<tag>" not in detail, "incorrect failure presentation")
    reject(lambda: build["assessment"]([[group | {"key": "bad"}], [group]]))
    with tempfile.TemporaryDirectory(prefix="ss-portable-test-") as tmp:
        parent = Path(tmp)
        files = {"readme.txt": b"test"}
        build["write"](parent, files, False)
        build["write"](parent, files, True)
        reject(lambda: build["write"](parent, files, False))
        reject(lambda: build["write"](parent, {"readme.txt": b"modified"}, True))
        reject(lambda: build["write"](parent, {"a.txt": b"a", "A.txt": b"b"}, False))
        reject(lambda: build["write"](parent, {"../file": b""}, False))
    print("PASS portable source, grades, escaping, timing precision, missing inputs and archive checks")


def round_trip(parent, packaged):
    info, files = build["collect"](parent)
    build["write"](packaged, files, True)
    name = build["NAME"]
    with tempfile.TemporaryDirectory(prefix="ss-unpack-") as tmp:
        unpack = Path(tmp) / "便携 SDK"
        unpack.mkdir()
        with ZipFile(packaged / (name + ".zip")) as z:
            require(len(z.namelist()) == len(files), "unexpected entries")
            for item, value in files.items():
                path = unpack / item
                path.parent.mkdir(parents=True, exist_ok=True)
                content = z.read(name + "/" + item)
                require(content == value, "different member " + item)
                with path.open("xb") as dest:
                    dest.write(content)

        def check(*args, expected=None):
            # Run the local source under test only after comparing all the bytes.
            require((unpack / "check-files.py").read_bytes() == (ROOT / "scripts/check-portable.py").read_bytes(),
                    "unexpected checker")
            result = subprocess.run([sys.executable, "-I", "check-files.py", *args],
                                    capture_output=True, cwd=unpack, timeout=360)
            output = (result.stdout + result.stderr).decode("utf8", "replace")
            if expected:
                require(result.returncode != 0 and expected in output, output)
            else:
                require(result.returncode == 0, output)

        check("--archives", "original")
        for row in info["packages"].values():
            for suffix in ("", ".sha256"):
                name = row["file"] + suffix
                require((unpack / "original" / name).read_bytes() == (parent / name).read_bytes(),
                        "could not recover original archive")
        check("--archives", "original", expected="use a new directory")
        start = unpack / "START.html"
        body = start.read_bytes()
        start.write_bytes(body + b" ")
        check(expected="changed file")
        start.write_bytes(body)
        inventory = unpack / "SHA256SUMS.txt"
        before = inventory.read_bytes()
        inventory.write_bytes(before.splitlines(keepends=True)[0] * 2 + before)
        check(expected="invalid checksum entry")
        inventory.write_bytes(before)
        check()
    print("PASS unpacked kit, three recovered ZIPs and checksums, no overwrite, changed file and duplicate entry")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--dir", type=Path, help="also check the three original archives and their portable bundle")
    cli.add_argument("--output", type=Path, help="separate location of the portable bundle")
    opts = cli.parse_args()
    if opts.output and not opts.dir:
        cli.error("--output requires --dir")
    controls()
    if opts.dir:
        round_trip(opts.dir.resolve(), (opts.output or opts.dir).resolve())
