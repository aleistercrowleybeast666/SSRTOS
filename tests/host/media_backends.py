"""Optional, offline storage reference tests. Vendor files are supplied locally."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys
import subprocess
import tempfile

from editor import ROOT, run

sys.path.insert(0, str(ROOT / "tests/hardware"))
import media_fixture as fixture
from media_fixture import PINS, LFS_DEFINES, HERE


def sources(kind, library, build):
    """Take exact bytes once. There are no wildcard or network dependencies."""
    build.mkdir()
    for name, digest in PINS[kind].items():
        raw = (library / name).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError("unreviewed input " + name)
        (build / name).write_bytes(raw)
    for name, content in fixture.inputs(kind).items():
        (build / name).write_bytes(content)
    fixture.check(build, "ram_" + kind)
    return "fat_ram.c" if kind == "fatfs" else "little_nor.c"


def native(kind, raw, project, opt, work):
    print("Testing", kind, opt, flush=True)
    cc = ["gcc", "-std=c11", opt, "-I", ROOT / "sdk/c/include", "-I", project,
          "-DMEDIA_TRANSFER=ss_service_storage_" + kind]
    if kind == "littlefs":
        cc += ["-D" + define for define in LFS_DEFINES]
    objects = []
    vendor = [project / name for name in PINS[kind] if name.endswith(".c")]
    for path in [*vendor, project / raw, project / ("ss_" + kind + ".c"), HERE / "native.c"]:
        flags = [] if path in vendor else ["-Werror", "-Wextra", "-Wall", "-Wpedantic"]
        obj = work / (path.stem + ".o")
        subprocess.run([*cc, *flags, "-c", path, "-o", obj], check=True, timeout=30)
        objects.append(obj)
    exe = work / "media.exe"
    subprocess.run(["gcc", *objects, "-o", exe], check=True, timeout=30)
    subprocess.run([exe], check=True, timeout=12)


def integration(kind, project):
    import json

    fixture.check(project, "ram_" + kind)
    for action, scope in (("build", "build"), ("test", "simulation")):
        print(kind, action, flush=True)
        run(action, project)
        report = run("verify", project, *(["--simulation"] if action == "test" else []))
        assert report["verification"]["status"] == "PASS"
        out = project / ".ss" / scope
        image = json.loads((out / "image.json").read_bytes())
        manifest = json.loads((out / "evidence.json").read_bytes())
        for name, digest in PINS[kind].items():
            if name.endswith((".h", ".c")):
                assert manifest["inputs"]["project"][name] == digest
        assert image["elf_sha256"] == report["elf_sha256"]
        if action == "test":
            text = json.loads((out / "report.json").read_bytes())["simulation_log"]
            assert "RESULT 0 FAULTS 0" in text and all(s in text for s in ("THREAD 0 ", "THREAD 1 "))
        print("PASS", kind, scope, image["elf_sha256"], image["flash"]["programmed_bytes"],
              image["ram"]["loaded_or_reserved"], flush=True)


def little_trials(library, work):
    """Rebuild the plan from the real library and exercise each phase in RAM."""
    from unittest.mock import patch
    import os
    import nor_fixture as nor
    for case, stage in nor.TRIALS.items():
        project = nor.create(work / case, case, library)
        if stage in (5, 7):
            token = "W25Q64JV@0x006000+8192:" + case + ":" + "4" * 64
            with patch.dict(os.environ, SSRTOS_NOR_SCRATCH=token):
                nor.confirm(case, "4"*64, True)
                for name, image, dap in ((case, "4"*64, False), (case, "3"*64, True),
                                         ("nor_clear" if stage == 5 else "nor_create", "4"*64, True)):
                    try:
                        nor.confirm(name, image, dap)
                    except SystemExit:
                        continue
                    raise ValueError("accepted a different external NOR operation")
        for opt in ("-O0", "-Os"):
            flags = ["gcc", "-std=c11", opt, "-I", ROOT / "sdk/c/include", "-I", project,
                     "-DNOR_STAGE=" + str(stage)]
            objects = []
            sources = ["profile_trial.c", "nor_littlefs.c"]
            if stage in (5, 6):
                sources.extend(["profile_ss_littlefs.c", "profile_lfs.c", "profile_lfs_util.c"])
            for name in sources:
                src = ROOT / "tests/host" / name if name == "nor_littlefs.c" else project / name
                warnings = [] if name.startswith("profile_lfs") else ["-Werror", "-Wall", "-Wextra", "-Wpedantic"]
                obj = project / (name + ".o")
                subprocess.run([*flags, *warnings, "-c", src, "-o", obj], check=True, timeout=20)
                objects.append(obj)
            exe = project / "trial.exe"
            subprocess.run(["gcc", *objects, "-o", exe], check=True, timeout=20)
            subprocess.run([exe], check=True, timeout=10)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fatfs", type=Path, help="FatFs src directory from STM32CubeH7 V1.12.1")
    parser.add_argument("--littlefs", type=Path, help="littlefs v2.11.2 directory")
    parser.add_argument("--integration", action="store_true", help="build and test the two-application firmware in QEMU")
    parser.add_argument("--projects", type=Path, help="keep new local RAM projects under this directory")
    args = parser.parse_args()
    if not any((args.fatfs, args.littlefs)):
        parser.error("supply at least one local library")
    for name, folder in (("fatfs", args.fatfs), ("littlefs", args.littlefs)):
        if folder:
            with tempfile.TemporaryDirectory(prefix="ss-media-") as work:
                if args.projects:
                    args.projects.mkdir(parents=True, exist_ok=True)
                d = (args.projects or Path(work)) / ("ram_" + name)
                model = sources(name, folder, d)
                for option in ("-O0", "-O2"):
                    native(name, model, d, option, Path(work))
                if name == "littlefs":
                    little_trials(folder, Path(work))
                if args.integration:
                    integration(name, d)
