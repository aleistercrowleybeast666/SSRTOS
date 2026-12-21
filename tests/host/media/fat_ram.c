#include "media_model.h"
#include "ff.h"
#include "diskio.h"
#include <string.h>

#define FAT_COUNT 128u
#define FAT_SECTOR 512u

static uint8_t s_blocks[FAT_COUNT * FAT_SECTOR];
static FATFS s_drive;
static MediaTraffic s_counts;
static uint32_t s_sync_failure;

DSTATUS disk_initialize(BYTE drive) { return (DSTATUS)(drive == 0u ? 0u : STA_NOINIT); }
DSTATUS disk_status(BYTE drive) { return disk_initialize(drive); }

DRESULT disk_read(BYTE drive, BYTE *out, DWORD start, UINT count)
{
    if (drive || !out || start >= FAT_COUNT || !count || count > FAT_COUNT - start) { return RES_PARERR; }
    memcpy(out, s_blocks + start * FAT_SECTOR, count * FAT_SECTOR);
    ++s_counts.reads;
    return RES_OK;
}

DRESULT disk_write(BYTE drive, const BYTE *data, DWORD start, UINT count)
{
    if (drive || !data || start >= FAT_COUNT || !count || count > FAT_COUNT - start) { return RES_PARERR; }
    memcpy(s_blocks + start * FAT_SECTOR, data, count * FAT_SECTOR);
    ++s_counts.writes;
    return RES_OK;
}

DRESULT disk_ioctl(BYTE drive, BYTE cmd, void *param)
{
    if (drive != 0u) { return RES_PARERR; }
    if (cmd == CTRL_SYNC)
    {
        ++s_counts.syncs;
        return s_sync_failure ? RES_ERROR : RES_OK;
    }
    if (!param) { return RES_PARERR; }
    switch (cmd)
    {
        case GET_SECTOR_COUNT: *(DWORD *)param = FAT_COUNT; return RES_OK;
        case GET_BLOCK_SIZE: *(DWORD *)param = 1u; return RES_OK;
        case GET_SECTOR_SIZE: *(WORD *)param = FAT_SECTOR; return RES_OK;
        default: return RES_PARERR;
    }
}

SsStorageResult Model_Mount(SsMediaState *medium, uint32_t fresh)
{
    if (fresh != 0u)
    {
        BYTE work[FAT_SECTOR];
        memset(s_blocks, 0, sizeof(s_blocks));
        if (f_mkfs("0:", FM_FAT | FM_SFD, 0u, work, sizeof(work)) != FR_OK) { return SS_STORAGE_IO; }
    }
    memset(&s_drive, 0, sizeof(s_drive));
    if (f_mount(&s_drive, "0:", 1u) != FR_OK) { return SS_STORAGE_IO; }
    *medium = (SsMediaState){0};
    return SS_STORAGE_OK;
}

SsStorageResult Model_Unmount(void)
{
    return f_mount(NULL, "0:", 0u) == FR_OK ? SS_STORAGE_OK : SS_STORAGE_IO;
}

void Model_FailSync(uint32_t active) { s_sync_failure = active; }
MediaTraffic Model_GetTraffic(void) { return s_counts; }
