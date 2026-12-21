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
                if args.integration:
                    integration(name, d)
