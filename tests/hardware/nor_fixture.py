"""Generate board-only projects outside the normal read-only example."""
from pathlib import Path
import argparse
import os

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = ROOT / "examples/storage_demo"
SOURCE = Path(__file__).resolve().parent / "stand/nor"
STAGES = {"nor_scan": 3, "nor_before": 0, "nor_program": 1,
          "nor_readback": 0, "nor_cleanup": 2, "nor_after": 0}
SCRATCH = 0x7000


def confirm(case, digest, dap):
    if STAGES.get(case) in (1, 2):
        phrase = f"W25Q64JV@0x{SCRATCH:06x}+4096:{case}:{digest}"
        if not dap or os.environ.get("SSRTOS_NOR_SCRATCH") != phrase:
            raise SystemExit("SS720 explicit external scratch sector, action and image approval required")


def inputs(case):
    if case not in STAGES:
        raise ValueError("unknown external flash fixture")
    result = {name: (ORIGIN / name).read_bytes() for name in
              ("hardware.toml", "quadspi.h", "w25q64.h", "w25q64.c")}
    system = (ORIGIN / "system.toml").read_text("utf8").replace('name = "storage_demo"', f'name = "{case}"')
    if case == "nor_scan":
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
    for name, data in inputs(case).items():
        path = d / name
        if path.resolve() != d.resolve() / name or path.read_bytes() != data:
            raise ValueError("changed or redirected external flash fixture: " + name)


def create(d, case):
    files = inputs(case)
    if not d.exists():
        d.mkdir(parents=True)
        for name, data in files.items():
            with (d / name).open("xb") as out:
                out.write(data)
    check(d, case)
    return d


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=STAGES, default="nor_scan", nargs="?")
    case = parser.parse_args().case
    print(create(ROOT / "target/demos/h743zi/scratch" / case, case))
