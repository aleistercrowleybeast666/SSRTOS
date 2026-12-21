#include "media_model.h"
#include "lfs.h"
#include <string.h>

#define BLOCKS 16u
#define SECTOR 4096u
#define GRANULE 16u
#define CACHE 256u

static uint8_t s_nor[BLOCKS][SECTOR];
static uint8_t s_read[CACHE], s_prog[CACHE], s_file[CACHE], s_lookahead[8];
static lfs_t s_fs;
static MediaTraffic s_counts;
static uint32_t s_sync_failure;

static int Nor_Valid(lfs_block_t block, lfs_off_t offset, lfs_size_t size)
{
    return block < BLOCKS && offset < SECTOR && size != 0u && size <= SECTOR - offset &&
           size % GRANULE == 0u && offset % GRANULE == 0u;
}

static int Nor_Read(const struct lfs_config *cfg, lfs_block_t block, lfs_off_t offset,
                    void *data, lfs_size_t size)
{
    (void)cfg;
    if (!Nor_Valid(block, offset, size)) { return LFS_ERR_INVAL; }
    memcpy(data, &s_nor[block][offset], size);
    ++s_counts.reads;
    return 0;
}

static int Nor_Program(const struct lfs_config *cfg, lfs_block_t block, lfs_off_t offset,
                       const void *data, lfs_size_t size)
{
    (void)cfg;
    if (!Nor_Valid(block, offset, size)) { return LFS_ERR_INVAL; }
    const uint8_t *src = data;
    for (lfs_size_t i = 0u; i < size; ++i)
    {
        if ((s_nor[block][offset + i] & src[i]) != src[i]) { return LFS_ERR_CORRUPT; }
    }
    memcpy(&s_nor[block][offset], src, size);
    ++s_counts.writes;
    return 0;
}

static int Nor_Erase(const struct lfs_config *cfg, lfs_block_t block)
{
    (void)cfg;
    if (block >= BLOCKS) { return LFS_ERR_INVAL; }
    memset(s_nor[block], 0xff, SECTOR);
    ++s_counts.erases;
    return 0;
}

static int Nor_Sync(const struct lfs_config *cfg)
{
    (void)cfg;
    ++s_counts.syncs;
    return s_sync_failure ? LFS_ERR_IO : 0;
}

static const struct lfs_config s_config = {
    .read = Nor_Read, .prog = Nor_Program, .erase = Nor_Erase, .sync = Nor_Sync,
    .read_size = GRANULE, .prog_size = GRANULE, .block_size = SECTOR, .block_count = BLOCKS,
    .block_cycles = 100, .cache_size = CACHE, .lookahead_size = sizeof(s_lookahead),
    .read_buffer = s_read, .prog_buffer = s_prog, .lookahead_buffer = s_lookahead
};

SsStorageResult Model_Mount(SsMediaState *medium, uint32_t fresh)
{
    memset(&s_fs, 0, sizeof(s_fs));
    if (fresh != 0u)
    {
        memset(s_nor, 0xff, sizeof(s_nor));
        if (lfs_format(&s_fs, &s_config) < 0) { return SS_STORAGE_IO; }
    }
    if (lfs_mount(&s_fs, &s_config) < 0) { return SS_STORAGE_IO; }
    *medium = (SsMediaState){.littlefs = &s_fs, .file_cache = s_file, .cache_bytes = sizeof(s_file)};
    return SS_STORAGE_OK;
}

SsStorageResult Model_Unmount(void)
{
    return lfs_unmount(&s_fs) == 0 ? SS_STORAGE_OK : SS_STORAGE_IO;
}

void Model_FailSync(uint32_t active) { s_sync_failure = active; }
MediaTraffic Model_GetTraffic(void) { return s_counts; }
