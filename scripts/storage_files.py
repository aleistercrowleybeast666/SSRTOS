"""Stage a Protected dual-owner RAM demo with one optional, user-supplied file system.

The mounted drive is an application-local test model. There is no probe,
physical disk driver, switch to a real medium or network dependency.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/hardware"))
import media_fixture as fixture

CARD = """#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_media.h"
#include "media_model.h"

/* Synchronous RAM callbacks finish inside this owner. No deferred driver,
 * DMA or open transfer can retain a client request. Never use this shim for
 * unbounded I/O, retries or polling on a physical device. */
static SsStorageResult Card_Transfer(void *context, SsStoragePhase phase,
    const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES])
{
    if (phase == SS_STORAGE_ABORT) { return SS_STORAGE_OK; }
    if (phase != SS_STORAGE_BEGIN) { return SS_STORAGE_STATE; }
    return FILE_TRANSFER(context, op, output);
}

void Card_Run(void)
{
    SsMediaState medium = {0};
    SsMediaNamespace files = {.volume = &medium, .count = 1u, .limit = 32u, .writable = 1u};
    SsStorageResult mounted = Model_Mount(&medium, 1u);
    for (;;)
    {
        if (mounted == SS_STORAGE_OK)
        {
            const MediaTraffic before = Model_GetTraffic();
            (void)ss_service_store_advance_try(Card_Transfer, &files);
            if (Model_GetTraffic().writes != before.writes)
            {
                /* A read of the previous value must survive a remount. */
                mounted = Model_Unmount();
                if (mounted == SS_STORAGE_OK) { mounted = Model_Mount(&medium, 0u); }
            }
        }
        (void)ss_kernel_job_complete();
    }
}
"""

# FatFs f_mkfs requires >=128 logical sectors. Fit the small example in a
# 64 KiB MPU partition with sparse backing. No out-of-range access and no
# success if the mapping would exceed the RAM budget.
SPARSE = """#define FAT_BACKED 64u
static uint8_t s_blocks[FAT_BACKED][FAT_SECTOR];
static uint8_t s_map[FAT_COUNT];
static uint32_t s_used;"""
READ = """for (UINT i = 0u; i < count; ++i)
    {
        const uint32_t slot = s_map[start + i];
        if (slot == 0u) { memset(out, 0, FAT_SECTOR); }
        else { memcpy(out, s_blocks[slot - 1u], FAT_SECTOR); }
        out += FAT_SECTOR;
    }"""
WRITE = """UINT needed = 0u;
    for (UINT i = 0u; i < count; ++i)
    {
        if (s_map[start + i] == 0u) { ++needed; }
    }
    if (needed > FAT_BACKED - s_used) { return RES_ERROR; }
    for (UINT i = 0u; i < count; ++i)
    {
        if (s_map[start + i] == 0u) { s_map[start + i] = (uint8_t)(++s_used); }
        memcpy(s_blocks[s_map[start + i] - 1u], data, FAT_SECTOR);
        data += FAT_SECTOR;
    }"""


def patch(files, name, before, after, count=1):
    src = files[name].decode("utf8").replace("\r\n", "\n")
    if src.count(before) != count:
        raise ValueError("unexpected template: " + name)
    files[name] = src.replace(before, after).encode("utf8")


def templates(kind):
    legacy = fixture.inputs(kind)
    files = {p: raw for p, raw in legacy.items() if not p.endswith(".toml")
             and p not in ("recorder.c", "sampler.c", "profile_ss_littlefs.c")}
    files["ss_fs_media.h"] = files.pop("ss_media.h")
    patch(files, "ss_fs_media.h", "__SS_MEDIA_H", "__SS_FS_MEDIA_H", 2)
    for name in ("media_internal.h", "media_model.h"):
        patch(files, name, '"ss_media.h"', '"ss_fs_media.h"')
    for name in ("audit.c", "control.c", "hardware.toml", "system.toml"):
        files[name] = (ROOT / "examples/dual_storage" / name).read_bytes()
    files["card.c"] = CARD.replace("FILE_TRANSFER", "ss_service_storage_" + kind).encode("ascii")
    sources = ["card.c", "ss_" + kind + ".c"]
    if kind == "fatfs":
        sources += ["fat_ram.c", "ff.c"]
        patch(files, "fat_ram.c", "static uint8_t s_blocks[FAT_COUNT * FAT_SECTOR];", SPARSE)
        patch(files, "fat_ram.c", "memcpy(out, s_blocks + start * FAT_SECTOR, count * FAT_SECTOR);", READ)
        patch(files, "fat_ram.c", "memcpy(s_blocks + start * FAT_SECTOR, data, count * FAT_SECTOR);", WRITE)
        patch(files, "fat_ram.c", "memset(s_blocks, 0, sizeof(s_blocks));",
              "s_used = 0u;\n        memset(s_map, 0, sizeof(s_map));")
        label = "FatFs"
    else:
        sources += ["profile_lfs.c", "profile_lfs_util.c", "profile_little_nor.c"]
        defs = "".join("#define " + flag + " 1\n" for flag in fixture.LFS_DEFINES)
        files["ss_littlefs.c"] = defs.encode("ascii") + files["ss_littlefs.c"]
        patch(files, "little_nor.c", "#define BLOCKS 16u", "#define BLOCKS 8u")
        label = "LittleFs"
    patch(files, "hardware.toml", "flash_bytes = 131072", "flash_bytes = 262144")
    patch(files, "system.toml", 'name = "dual_storage"', f'name = "dual_{kind}"')
    patch(files, "system.toml", 'filesystem = "Raw"\nbuffer_bytes = 1024',
          f'filesystem = "{label}"\nbuffer_bytes = 1024')
    patch(files, "system.toml", 'sources = ["card.c"]\nrt_class = "SoftRt"\nflash_bytes = 8192\nram_bytes = 16384',
          f'sources = {json.dumps(sources)}\nrt_class = "SoftRt"\nflash_bytes = 65536\nram_bytes = 65536')
    # Allocate the largest MPU partition first. Do not change window order.
    parts = files["system.toml"].split(b"[[apps]]")
    if len(parts) != 4 or not parts[2].startswith(b'\nname = "card"'):
        raise ValueError("expected dual-storage project")
    files["system.toml"] = b"[[apps]]".join([parts[0], parts[2], parts[1], parts[3]])
    return files


def stage(dest, kind, source):
    files = templates(kind)
    for name, digest in fixture.PINS[kind].items():
        raw = (source / name).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError("unreviewed input: " + name)
        files[name] = raw
    dest.mkdir(parents=True)
    for name, raw in files.items():
        with (dest / name).open("xb") as f:
            f.write(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory")
    parser.add_argument("kind", choices=fixture.PINS)
    parser.add_argument("upstream", type=Path, help="reviewed source directory, including license")
    options = parser.parse_args()
    stage(options.output, options.kind, options.upstream)
    print("RAM demonstration created. Run 'ss test' against the new directory.")
