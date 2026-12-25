"""Check both optional Protected RAM file systems. Input archives stay outside Git."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import alpha_support as c
from alpha_support import require

sys.path.insert(0, str(c.ROOT / "scripts"))
import storage_files as demo

DATA = c.RECORDS / "storage-files.json"
KINDS = {"fatfs": ("FatFs", "f_mount"), "littlefs": ("LittleFs", "lfs_mount")}


def expected(kind):
    source = {p: sha256(b).hexdigest() for p, b in demo.templates(kind).items()}
    return {**source, **demo.fixture.PINS[kind]}


def headers():
    # Exercise both orders of the SDK (physical blocks) and FS (file namespaces)
    # headers without requiring any vendor sources.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "ss_fs_media.h").write_bytes(demo.templates("fatfs")["ss_fs_media.h"])
        for names in (["ss_fs_media.h", "ss_media.h"], ["ss_media.h", "ss_fs_media.h"]):
            test = "".join(f'#include "{h}"\n' for h in names * 2)
            test += "void Volume_Inspect(SsMediaExtent *a, SsMediaNamespace *b);\n"
            for cc, mode, std in [("gcc", "c", "c11"), ("g++", "c++", "c++17")]:
                subprocess.run([cc, "-x", mode, "-std=" + std, "-Werror", "-Wall", "-Wextra", "-Wpedantic",
                                "-fsyntax-only", "-I", root, "-I", c.ROOT / "sdk/c/include", "-"],
                               input=test.encode(), check=True, timeout=15)


def capture(project, kind):
    project = project.resolve()
    source = expected(kind)
    require(source == c.files(project), "unreviewed storage demo tree")
    for extra in ([], ["--simulation"]):
        subprocess.run([os.environ.get("SSRTOS_CLI", "ss"), "verify", project, *extra],
                       check=True, timeout=120, stdout=subprocess.DEVNULL)
    row, extra, tools, sdk = c.board_delta.inspect(project)
    require(sdk == c.lineage.current() and tools == c.read(c.board_delta.BUILDS)["tools"][row["source"]["toolchain"]],
            "unknown firmware builder")
    out, sim = (project / ".ss" / n for n in ("build", "simulation"))
    ev = c.read(sim / "evidence.json")
    apps = {}
    for name, elf in [("kernel", out / "firmware.elf"),
                      *[(str(i), out / f"app_{i}/app.elf") for i in range(3)]]:
        names = set(subprocess.check_output(["arm-none-eabi-nm", elf], text=True,
                                            timeout=15).split())
        present = names.intersection({"f_mount", "lfs_mount", "ss_driver_media_try",
                                      "ss_service_storage_fatfs", "ss_service_storage_littlefs"})
        require(present == ({KINDS[kind][1], "ss_service_storage_" + kind} if name == "0" else set()),
                "wrong owner or unused file system linked")
        apps[name] = dict(elf=c.digest(elf), symbols=sorted(present))
    instances = c.read(out / "services.json")["background"]["instances"]
    return dict(sdk=c.identity(sdk), sources=source, build=row, theorems=extra["theorems"],
                partition=apps, checked=c.now(), owners=[(i["owner"] + "/" + i["filesystem"]) for i in instances],
                simulation=dict(inputs=c.identity(ev["inputs"]), tools=ev["toolchain"],
                                elf=c.digest(sim / "firmware.elf"),
                                log=(sim / "simulation.log").read_text("utf8").splitlines()))


def check(records, *, fresh=False):
    require(records.keys() == KINDS.keys(), "missing optional FS case")
    sdk = c.lineage.current() if fresh else c.lineage.campaign()
    proxy = {n: c.digest(c.ROOT / n) for n in
             ("tests/simulation/include/ss_probe.h", "tests/simulation/include/ss_context_probe.h")}
    for k, r in records.items():
        code = {n: v for n, v in expected(k).items() if n != "LICENSE.md"}
        fw, sim, parts = r["build"], r["simulation"], r["partition"]
        require(r["sources"] == expected(k) and r["sdk"] == c.identity(sdk)
                and fw["source"]["inputs"] == c.identity(dict(project=code, sdk=sdk)) and fw["project"] == code
                and fw["source"]["toolchain"] in c.read(c.board_delta.BUILDS)["tools"]
                and r["owners"] == ["card/" + KINDS[k][0], "audit/Raw"] and fw["mode"] == "Protected"
                and r["theorems"] > 0 and parts["kernel"]["elf"] == fw["elf"]
                and set(parts) == {"kernel", "0", "1", "2"}, "invalid project or partition")
        for name, app in parts.items():
            require(c.replay.digest(app["elf"]) and app["symbols"] ==
                    (sorted([KINDS[k][1], "ss_service_storage_" + k]) if name == "0" else []),
                    "unexpected partition symbols")
        log = sim["log"]
        require(sim["inputs"] == c.identity(dict(project=code, sdk={**sdk, **proxy}))
                and c.replay.digest(sim["tools"]) and c.replay.digest(sim["elf"]) and fw["elf"] != sim["elf"]
                and log[0].startswith("PASS SSRTOS dual_" + k + " firmware self-test on netduinoplus2 ")
                and all(any(line.startswith(f"THREAD {i} pc=") for line in log) for i in range(3))
                and log[-1] == "RESULT 0 FAULTS 0", "unexpected QEMU exit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fatfs", type=Path, help="built project, including QEMU output")
    parser.add_argument("--littlefs", type=Path)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--records-only", action="store_true", help="skip the host C/C++ compiler")
    args = parser.parse_args()
    if not args.records_only:
        headers()
    else:
        require(not (args.fatfs or args.littlefs or args.save), "offline only")
    if args.fatfs or args.littlefs or args.save:
        require(args.fatfs and args.littlefs, "provide both built projects")
        data = {k: capture(getattr(args, k), k) for k in KINDS}
    else:
        data = c.read(DATA)
    check(data, fresh=bool(args.fatfs))
    if args.save:
        c.write_new(DATA, data)
    print("PASS", "" if args.records_only else "both header orders in C/C++,", "Protected optional RAM builds and QEMU evidence",
          "live artifact checks" if args.fatfs else "stored evidence")
