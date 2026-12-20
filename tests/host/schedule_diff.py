"""Optional A/B test against a pinned source revision. Requires rustc and Git or --before."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "060ddb1a7f467ad56cf87612981052ed52eb7ea9"
REFERENCE = "2c4e5ed713b073ce562ad8359118f7c52f32321d161fc7653ac601d2854cab12"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, help="previous kernel/src/time.rs from 060ddb1")
    previous = parser.parse_args().before
    raw = previous.read_bytes() if previous else subprocess.check_output(
        ["git", "show", COMMIT + ":kernel/src/time.rs"], cwd=ROOT)
    raw = raw.replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != REFERENCE:
        raise ValueError("reference kernel revision differs")
    with tempfile.TemporaryDirectory(prefix="ss-schedule-") as directory:
        home = Path(directory)
        (home/"original.rs").write_bytes(raw)
        shutil.copyfile(ROOT/"kernel/src/time.rs", home/"current.rs")
        shutil.copyfile(Path(__file__).with_suffix(".rs"), home/"check.rs")
        core = home/"libss_core.rlib"
        test = home/"compare.exe"
        subprocess.run(["rustc", "--edition=2021", "--crate-name", "ss_core", "--crate-type=rlib",
                        "-O", ROOT/"core/src/lib.rs", "-o", core], cwd=home, check=True)
        subprocess.run(["rustc", "--edition=2021", "-O", "-C", "debug-assertions=on", "check.rs",
                        "--extern", f"ss_core={core}", "-o", test], cwd=home, check=True)
        subprocess.run([test], cwd=home, check=True)


if __name__ == "__main__":
    main()
