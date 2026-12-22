"""Shared offline checks and explicit, already-programmed target checks for the preview."""
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests" / name) for name in ("hardware", "acceptance")]
import board_delta
import physical
import prepare
import revision
import swd
from baseline import identity, replay, require

BOARDS = ("f407ve", "g474rc", "h743zi")
RECORDS = HERE / "results"
read = replay.read
digest = physical.digest


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_new(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


def config(project):
    return tuple(tomllib.loads((project / (k + ".toml")).read_text("utf8"))
                 for k in ("hardware", "system"))


def files(folder):
    return {p.relative_to(folder).as_posix(): digest(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name != ".bench-generated" and ".ss" not in p.relative_to(folder).parts}


def describe(make, *args):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve() / "fixture"
        make(folder, *args)
        return files(folder), *config(folder)


def from_stand(folder, board, case):
    require(board in BOARDS, "unsupported board")
    with tempfile.TemporaryDirectory() as tmp:
        path = prepare.prepare(board, case, Path(tmp))
        shutil.copytree(path, folder, ignore=shutil.ignore_patterns(".bench-generated"))


def check_receipt(row, fixture):
    expected, hw, system = fixture
    physical.check_identity(row, hw, system)
    src = row["source"]
    sdk = revision.current_sdk()
    require(src["project"] == expected and src["sdk"] == identity(sdk)
            and src["inputs"] == identity(dict(project=expected, sdk=sdk)), "project or runtime drift")
    require(src["toolchain"] in read(board_delta.BUILDS)["tools"], "unreviewed reference tools")
    require(row["rates"]["cpu_hz"] == row["rates"]["systick_hz"] == hw["cpu_hz"], "clock mismatch")
    return row["observation"]


def confirmed(project, fixture, expected_elf):
    """Check the project, CLI proof/evidence and allowed flash segments before accessing a probe."""
    expected, hw, system = fixture
    require(config(project) == (hw, system) and files(project) == expected, "unexpected experiment sources")
    row, extra, tools, sdk = board_delta.inspect(project, verify=True)
    require(sdk == revision.current_sdk() and row["project"] == expected and row["mode"] == system["mode"]
            and row["elf"] == expected_elf and tools == read(board_delta.BUILDS)["tools"][row["source"]["toolchain"]],
            "check exact ELF, mode and tools")
    out = project / ".ss/build"
    raw = (out / "firmware.elf").read_bytes()
    ranges = swd.flash_ranges(raw, hw["mcu"], min(hw["flash_bytes"], 131072))
    require(physical.sha256(raw).hexdigest() == expected_elf and all(
        0x08000000 <= start < start + len(data) <= 0x08020000 for start, data in ranges), "out of bounds")
    return out, read(out / "image.json"), ranges


def receipt(program, project, observation):
    """Keep only public fields. No adapter identity, debugger logs or host paths."""
    program = {k: v for k, v in program.items() if k != "probe"}
    with tempfile.TemporaryDirectory() as tmp:
        write_new(Path(tmp) / "flash.json", program)
        write_new(Path(tmp) / "observation.json", observation)
        return physical.collect(project, Path(tmp))


def observation(program, test, **details):
    keys = ("board", "model", "elf", "cpuid", "idcode")
    return dict(**{k: program[k] for k in keys}, test=test, observed_utc=now(), **details)


def connection(serial, model, directory, lines, *, timeout=90):
    (directory / "read.cfg").write_text("\n".join(lines) + "\n", "ascii", newline="\n")
    cmd = swd.interface(serial) + ["-f", "target/" + swd.DEVICES[model].target + ".cfg",
                                   "-c", "reset_config none", "-c", "adapter speed 1000", "-f", "read.cfg"]
    return swd.invoke(cmd, cwd=directory, timeout=timeout, retry_examine=True)


def verify_segments(directory, segments, prefix):
    for n, (_, data) in enumerate(segments):
        require((directory / f"{prefix}{n}.bin").read_bytes() == data, "different installed firmware")


def dump_segments(segments, prefix):
    return [f"dump_image {prefix}{n}.bin {a:#x} {len(data)}" for n, (a, data) in enumerate(segments)]
