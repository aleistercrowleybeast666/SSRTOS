"""Generate board-only projects outside the normal read-only example."""
from pathlib import Path
from hashlib import sha256
import argparse
import json
import media_fixture
import os

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = ROOT / "examples/storage_demo"
SOURCE = Path(__file__).resolve().parent / "stand/nor"
STAGES = {"nor_scan": 3, "nor_before": 0, "nor_program": 1,
          "nor_readback": 0, "nor_cleanup": 2, "nor_after": 0}
TRIALS = {"nor_create": 5, "nor_mount": 6, "nor_clear": 7, "nor_empty": 8}
CASES = {**STAGES, "nor_map": 4, **TRIALS}
SCRATCH = 0x7000


def confirm(case, digest, dap):
    if TRIALS.get(case) in (5, 7):
        phrase = f"W25Q64JV@0x006000+8192:{case}:{digest}"
        if not dap or os.environ.get("SSRTOS_NOR_SCRATCH") != phrase:
            raise SystemExit("SS720 explicit two-sector littlefs operation and image approval required")
    if STAGES.get(case) in (1, 2):
        phrase = f"W25Q64JV@0x{SCRATCH:06x}+4096:{case}:{digest}"
        if not dap or os.environ.get("SSRTOS_NOR_SCRATCH") != phrase:
            raise SystemExit("SS720 explicit external scratch sector, action and image approval required")


def little_project(result, system, stage):
    """Build one fixed image. Do not include any write command in the reader."""
    settings = f"#define NOR_STAGE {stage}\n"
    result["w25q64.h"] = result["w25q64.h"].replace(b"0x007ff000", b"0x00006000").replace(
        b"UINT32_C(4096)", b"UINT32_C(8192)")
    for name in ("lfs_trial.c", "lfs_trial.h", "lfs_board.c", "lfs_plan.h", "lfs_flash.c"):
        result[name] = (SOURCE / name).read_bytes()
    result["profile_board.c"] = (settings + '#include "lfs_board.c"\n').encode("ascii")
    result["profile_flash.c"] = (settings + '#include "w25q64.c"\n#include "lfs_flash.c"\n').encode("ascii")
    sources = ["profile_board.c", "profile_flash.c", "profile_trial.c"]
    if stage in (5, 6):
        settings += "".join(f"#define {flag} 1\n" for flag in media_fixture.LFS_DEFINES)
        for name in ("ss_media.h", "media_internal.h", "ss_littlefs.c"):
            result[name] = (media_fixture.ADAPTER / name).read_bytes()
        result["freestanding.h"] = (media_fixture.HERE / "freestanding.h").read_bytes()
        for name in ("lfs.c", "lfs_util.c", "ss_littlefs.c"):
            profile = "profile_" + name
            prefix = '#include "freestanding.h"\n' if name == "lfs.c" else ""
            result[profile] = (settings + prefix + f'#include "{name}"\n').encode("ascii")
            sources.append(profile)
    result["profile_trial.c"] = (settings + '#include "lfs_trial.c"\n').encode("ascii")
    return system.replace('["storage.c", "w25q64.c", "readonly.c"]', json.dumps(sources)).replace(
        "stack_bytes = 4096", "stack_bytes = 12288")


def pins(case):
    return media_fixture.PINS["littlefs"] if TRIALS.get(case) in (5, 6) else {}


def digests(case):
    local = {name: sha256(data).hexdigest() for name, data in inputs(case).items()}
    return {**local, **{k: v for k, v in pins(case).items() if k.endswith((".h", ".c"))}}


def inputs(case):
    if case not in CASES:
        raise ValueError("unknown external flash fixture")
    result = {name: (ORIGIN / name).read_bytes() for name in
              ("hardware.toml", "quadspi.h", "w25q64.h", "w25q64.c")}
    system = (ORIGIN / "system.toml").read_text("utf8").replace('name = "storage_demo"', f'name = "{case}"')
    if case in TRIALS:
        system = little_project(result, system, TRIALS[case])
    elif case == "nor_map":
        system = system.replace('"storage.c", "w25q64.c", "readonly.c"', '"map.c"')
        result["map.c"] = (SOURCE / "map.c").read_bytes()
        # The survey starts at address zero. Keep the upper bound and
        # strict warnings without emitting an unsigned comparison to zero.
        result["w25q64.c"] = result["w25q64.c"].replace(
            b"address < NOR_BASE || address > NOR_BASE + NOR_BYTES - NOR_BLOCK",
            b"address > NOR_BYTES - NOR_BLOCK")
        result["w25q64.h"] = result["w25q64.h"].replace(b"0x007ff000", b"0x00000000").replace(
            b"UINT32_C(4096)", b"UINT32_C(32768)")
    elif case == "nor_scan":
        system = system.replace('"storage.c", "w25q64.c", "readonly.c"', '"scan.c", "w25q64.c"')
        result["scan.c"] = (SOURCE / "scan.c").read_bytes()
    else:
        result["w25q64.h"] = result["w25q64.h"].replace(b"0x007ff000", f"0x{SCRATCH:08x}".encode())
        result["storage.c"] = (ORIGIN / "storage.c").read_bytes()
        if STAGES[case] == 0:
            result["readonly.c"] = (ORIGIN / "readonly.c").read_bytes()
        else:
            system = system.replace('"readonly.c"', '"action.c", "command.c"')
            result["action.h"] = (SOURCE / "action.h").read_bytes()
            for source in ("action.c", "command.c"):
                result[source] = (f"#define NOR_STAGE {STAGES[case]}\n".encode()
                                  + (SOURCE / source).read_bytes())
    result["system.toml"] = system.encode()
    return result


def check(d, case):
    for name, digest in {**digests(case), **pins(case)}.items():
        path = d / name
        if path.resolve() != d.resolve() / name or sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("changed or redirected external flash fixture: " + name)


def create(d, case, library=None):
    files = inputs(case)
    if not d.exists():
        for name, digest in pins(case).items():
            if library is None:
                raise ValueError("supply --littlefs with the reviewed v2.11.2 source directory")
            data = (library / name).read_bytes()
            if sha256(data).hexdigest() != digest:
                raise ValueError("littlefs source differs " + name)
            files[name] = data
        d.mkdir(parents=True)
        for name, data in files.items():
            with (d / name).open("xb") as out:
                out.write(data)
    check(d, case)
    return d


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES, default="nor_scan", nargs="?")
    parser.add_argument("--littlefs", type=Path)
    args = parser.parse_args()
    print(create(ROOT / "target/demos/h743zi/scratch" / args.case, args.case, args.littlefs))
