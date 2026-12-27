"""Reproduce the read-only historical website projection from the pinned Git tree."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "website"))
import preview


def check_port_sources():
    """Verify every digest used by the offline draft against its own bench tree."""
    descriptor = preview.port_inputs.descriptor()
    with tempfile.TemporaryDirectory() as temp:
        archive = Path(temp) / "bench.zip"
        subprocess.run(["git", "archive", "--format=zip", "-0", "--output", archive, descriptor["base"]],
                       cwd=ROOT, check=True, timeout=120)
        with zipfile.ZipFile(archive) as tree:
            original = {key: sha256(tree.read(key)).hexdigest() for key in descriptor["files"]}
    if original != preview.historical_inputs():
        raise ValueError("historical port manifest differs from the archived bench tree")
    print("PASS historical bench projection", len(original), "inputs", descriptor["base"])


def replay():
    check_port_sources()
    cmd = """
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / "website"))
import binding, site_data
record = site_data.snapshot(binding.ident(), sys.argv[1], False)
Path("../projection.json").write_bytes(json.dumps(record, separators=(",", ":"), ensure_ascii=False,
                                                sort_keys=True).encode("utf8"))
"""
    with tempfile.TemporaryDirectory(prefix="ssrtos-archive-") as temp:
        archive = Path(temp) / "source.zip"
        source = Path(temp) / "tree"
        subprocess.run(["git", "archive", "--format=zip", "-0", "--output", archive, preview.HISTORY],
                       cwd=ROOT, check=True, timeout=120)
        with zipfile.ZipFile(archive) as tree:
            for name in tree.namelist():
                if ":" in name or not (source / name).resolve().is_relative_to(source.resolve()):
                    raise ValueError("invalid archive member")
            tree.extractall(source)
        subprocess.run([sys.executable, "-I", "-B", "-c", cmd, preview.HISTORY], cwd=source,
                       check=True, timeout=300)
        data = (Path(temp) / "projection.json").read_bytes()
        if data != (ROOT / preview.ARCHIVE).read_bytes() or sha256(data).hexdigest() != preview.SHA:
            raise ValueError("archived reference projection changed")
    print("PASS historical website replay", preview.HISTORY, preview.SHA)


if __name__ == "__main__":
    replay()
