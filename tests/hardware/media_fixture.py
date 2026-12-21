"""Pinned, in-RAM file system fixtures for the reference F407. No peripheral I/O."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "tests/host/media"
ADAPTER = ROOT / "community/storage"
PINS = {
    "fatfs": {
        "ff.c": "d63c152f2c6cb10388b7ec8721c6510c5632ef46ceb55e77af3acc737788cf3a",
        "ff.h": "e05e0fa39f796590e03bf8ca369ea61fe3e567e7d00a6fe258508972ac54e845",
        "diskio.h": "d6c1d42c52a72796f7d2d4ebea1420026f55eb8bc4d31ff29f763ba4c9116f1a",
    },
    "littlefs": {
        "lfs.h": "51c8215142691c2c177ef757ad09c95d96d75e5260eb403368d59ed14d5f11c0",
        "lfs.c": "41b7aa8d6e1601ef26129399cc2e5988e736c82a4b89e31183be787722aebf07",
        "lfs_util.h": "548d46aa524dc7449e16739286c1a422a52f9de727ff0be0c2ffc5593f5ca981",
        "lfs_util.c": "f2fbde533670560434bd9f5a547174cc7c5a4670a02c47b4bd85180dced8b2ec",
        "LICENSE.md": "0cb4ff1daf5fdc1359c6a6ee3116092f08fc100c9d58b1b77ab17bfd801f856d",
    }
}

LFS_DEFINES = ["LFS_NO_MALLOC", "LFS_NO_DEBUG", "LFS_NO_WARN", "LFS_NO_ERROR", "LFS_NO_ASSERT", "LFS_NO_INTRINSICS"]


CASES = {"ram_" + k for k in PINS}


def inputs(kind):
    if kind not in PINS:
        raise ValueError("unreviewed file system test")
    result = {}
    model = "fat_ram.c" if kind == "fatfs" else "little_nor.c"
    for file in [model, "media_model.h"] + (["ffconf.h", "integer.h"] if kind == "fatfs" else []):
        result[file] = (HERE / file).read_bytes()
    for file in ("ss_media.h", "media_internal.h", "ss_" + kind + ".c"):
        result[file] = (ADAPTER / file).read_bytes()
    base = ROOT / "examples/multiboard_demo"
    result["hardware.toml"] = (base / "hardware.toml").read_bytes()
    system = (base / "system.toml").read_text("utf8")
    system = system.replace('name = "multiboard_demo"', f'name = "ram_{kind}"')
    system = system.replace('"Protected"', '"Standard"').replace("mpu = true", "mpu = false")
    system = system.replace("recovery = true", "recovery = false").replace('recovery = "stop_app"', "")
    system = system.replace('opt = "0"', 'opt = "s"').replace("lean = true", "lean = false")
    sources = ["recorder.c", model, "ss_" + kind + ".c"]
    if kind == "fatfs":
        sources.append("ff.c")
    else:
        # Preserve upstream bytes verbatim. Include the local non-allocating profile
        # consistently in the library, in the adapter and in the board model.
        result["freestanding.h"] = (HERE / "freestanding.h").read_bytes()
        for name in ("lfs.c", "lfs_util.c", model, "ss_littlefs.c"):
            source = "profile_" + name
            settings = "".join("#define " + flag + " 1\n" for flag in LFS_DEFINES)
            if name == "lfs.c":
                settings += '#include "freestanding.h"\n'
            result[source] = (settings + f'#include "{name}"\n').encode("ascii")
        sources = ["recorder.c", "profile_lfs.c", "profile_lfs_util.c",
                   "profile_" + model, "profile_ss_littlefs.c"]
    system = system.replace('["recorder.c"]', json.dumps(sources))
    recorder = (base / "recorder.c").read_text("utf8")
    a, b = recorder.index("    uint8_t store[8]"), recorder.index("    SsStorageServer server")
    callback = "ss_service_storage_" + kind
    startup = """
    SsMediaState medium = {0};
    SsMediaNamespace volume = {.volume = &medium, .count = 1u, .limit = 8u, .writable = 1u};
    const SsStorageOp seed = {.action = SS_STORAGE_WRITE, .length = 8u};
    uint8_t result[SS_STORAGE_BYTES] = {0};
    if (Model_Mount(&medium, 1u) != SS_STORAGE_OK) { Recorder_Fail(21u); }
    if (MEDIA_TRANSFER(&volume, &seed, result) != SS_STORAGE_OK) { Recorder_Fail(22u); }
""".replace("MEDIA_TRANSFER", callback)
    recorder = '#include "media_model.h"\n' + recorder[:a] + startup + recorder[b:]
    recorder = recorder.replace("ss_service_storage_memory", callback)
    recorder = recorder.replace("        Recorder_Consume(log, round);", """
        if ((round & 1u) == 0u)
        {
            if (Model_Unmount() != SS_STORAGE_OK ||
                Model_Mount(&medium, 0u) != SS_STORAGE_OK) { Recorder_Fail(23u); }
        }
        Recorder_Consume(log, round);""")
    result["system.toml"] = system.encode()
    result["recorder.c"] = recorder.encode()
    result["sampler.c"] = (base / "sampler.c").read_bytes()
    return result


def digests(kind):
    own = {name: sha256(content).hexdigest() for name, content in inputs(kind).items()}
    return {**own, **{k: v for k, v in PINS[kind].items() if k.endswith((".c", ".h"))}}


def check(project, case):
    if case not in CASES:
        raise ValueError("unknown RAM profile")
    for name, digest in digests(case[4:]).items():
        path = project / name
        if path.resolve() != project.resolve() / name or sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("RAM test source does not match " + name)
