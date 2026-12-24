/* Optional drive-0 binding, FatFs R0.12c. Synchronous disk callbacks run
 * only in the SoftRt worker. No user callback runs inside a system call. */
#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_fat_card.h"
#include "ss_fs_media.h"

#include "ff.h"
#include "diskio.h"
#include <string.h>

#if _FATFS != 68300 || _MIN_SS != 512 || _MAX_SS != 512 || _VOLUMES != 1
#error "FatFs R0.12c, one drive, 512 byte sectors required"
#endif
#if _FS_REENTRANT || _USE_LFN || _USE_TRIM || _FS_EXFAT
#error "This profile requires a single owner with short names and no TRIM"
#endif
#if _FS_READONLY == SS_STORAGE_WRITABLE
#error "FatFs mode and the service grant disagree"
#endif
#if (defined(SS_STORAGE_CONTROLLER_SDIO) + defined(SS_STORAGE_CONTROLLER_SDMMC1) + \
     defined(SS_STORAGE_CONTROLLER_SDMMC2)) != 1
#error "Bind this owner to a native SD controller"
#endif

#if !defined(SS_STORAGE_CARD_FIRST) || !defined(SS_STORAGE_CARD_COUNT) || !defined(SS_STORAGE_CARD_WINDOW_END)
#error "Use a single contiguous SD grant and one periodic window"
#endif
#define CARD_FIRST SS_STORAGE_CARD_FIRST
#define CARD_COUNT SS_STORAGE_CARD_COUNT
#define CARD_WINDOW_END SS_STORAGE_CARD_WINDOW_END
#define CARD_LAUNCH_TICKS ((SS_STORAGE_CARD_TICK_HZ * 330u + 999u) / 1000u)
#define CARD_FILE_LIMIT 4096u
#define CARD_SECTOR 512u
#define CARD_BATCH SS_STORAGE_CARD_MAX_BLOCKS
#define CARD_MAX_IO 256u
#define CARD_MAX_POLLS 2000000u
#define CARD_GUARD_TICKS 8u
_Static_assert(CARD_BATCH >= 1u && CARD_BATCH <= 4u, "card batch width");
_Static_assert(CARD_COUNT >= 128u && CARD_COUNT - 1u <= UINT32_MAX - CARD_FIRST,
               "card grant must fit in the 32 bit LBA space");
_Static_assert(CARD_LAUNCH_TICKS > CARD_GUARD_TICKS && CARD_WINDOW_END > CARD_LAUNCH_TICKS,
               "review the periodic card schedule");

typedef struct
{
    FATFS fs;
    SsMediaState volume;
    SsTick start;
    uint32_t operations;
    uint32_t polls;
    SsStorageResult failure;
    uint8_t active;
    uint8_t ready;
    uint8_t mounted;
    uint8_t pending;
} FatDisk;

static FatDisk s_disk;

static DRESULT Disk_Fail(SsStorageResult error)
{
    if (s_disk.failure == SS_STORAGE_OK) { s_disk.failure = error; }
    s_disk.ready = 0u;
    s_disk.volume.faulted = 1u;
    return RES_ERROR;
}

static SsStorageResult Disk_Begin(void)
{
    if (s_disk.failure != SS_STORAGE_OK) { return s_disk.failure; }
    if (s_disk.active != 0u || s_disk.pending != 0u) { return SS_STORAGE_BUSY; }
    s_disk.active = 1u;
    s_disk.operations = 0u;
    s_disk.polls = 0u;
    s_disk.start = ss_kernel_time_now();
    return SS_STORAGE_OK;
}

static SsStorageResult Disk_Finish(SsStorageResult status)
{
    s_disk.active = 0u;
    if (s_disk.failure != SS_STORAGE_OK) { return s_disk.failure; }
    if (s_disk.pending != 0u) { return SS_STORAGE_QUARANTINED; }
    if (status == SS_STORAGE_IO || status == SS_STORAGE_TIMEOUT) { s_disk.failure = status; }
    return status;
}

/* Keep headroom in the configured window. A thread may suspend here with
 * its own stack and grant. It holds no cross-application lock. */
static SsStorageResult Disk_TimeLeft(SsTick guard)
{
    for (unsigned pass = 0u; pass < 2u; ++pass)
    {
        SsBudget b;
        if (ss_kernel_time_now() - s_disk.start >= SS_STORAGE_TIMEOUT_TICKS)
        {
            return SS_STORAGE_TIMEOUT;
        }
        if (ss_kernel_thread_budget(&b) != SS_OK) { return SS_STORAGE_STATE; }
        if (b.app_remaining > guard && b.thread_remaining > guard &&
            b.frame_phase < CARD_WINDOW_END - guard)
        {
            return SS_STORAGE_OK;
        }
        if (pass != 0u || ss_kernel_job_complete() != SS_OK) { return SS_STORAGE_STATE; }
    }
    return SS_STORAGE_STATE;
}

static DRESULT Disk_Cancel(uint32_t action, uint32_t lba, uint32_t count, SsStorageResult reason)
{
    const SsResult cancelled = ss_driver_card_try(SS_STORAGE_DEVICE, action | SS_MEDIA_CANCEL,
        lba, count, NULL);
    if (cancelled != SS_OK) { return Disk_Fail(SS_STORAGE_QUARANTINED); }
    s_disk.pending = 0u;
    return Disk_Fail(reason);
}

static DRESULT Disk_Chunk(uint32_t action, uint32_t lba, uint32_t count, uint8_t *buffer)
{
    if (s_disk.operations >= CARD_MAX_IO) { return Disk_Fail(SS_STORAGE_TIMEOUT); }
    ++s_disk.operations;
    SsStorageResult available = Disk_TimeLeft(CARD_LAUNCH_TICKS);
    if (available != SS_STORAGE_OK) { return Disk_Fail(available); }
    SsResult r = ss_driver_card_try(SS_STORAGE_DEVICE, action, lba, count,
        action == SS_MEDIA_PROGRAM ? buffer : NULL);
    if (r != SS_WOULD_BLOCK)
    {
        return Disk_Fail(r == SS_FAULT ? SS_STORAGE_QUARANTINED : SS_STORAGE_IO);
    }
    s_disk.pending = 1u;
    while (s_disk.polls < CARD_MAX_POLLS)
    {
        if ((s_disk.polls++ & 15u) == 0u)
        {
            available = Disk_TimeLeft(CARD_GUARD_TICKS);
            if (available != SS_STORAGE_OK) { return Disk_Cancel(action, lba, count, available); }
        }
        r = ss_driver_card_try(SS_STORAGE_DEVICE, action | SS_MEDIA_POLL, lba, count,
            action == SS_MEDIA_READ ? buffer : NULL);
        if (r == SS_WOULD_BLOCK) { continue; }
        if (r == SS_OK)
        {
            s_disk.pending = 0u;
            return RES_OK;
        }
        if (r == SS_FAULT) { return Disk_Fail(SS_STORAGE_QUARANTINED); }
        /* Timeout and device I/O errors already terminated the transaction.
         * If a local argument or grant error prevented polling, request
         * cancellation before relinquishing the volume. */
        if (r == SS_INVALID || r == SS_DENIED || r == SS_STATE)
        {
            return Disk_Cancel(action, lba, count, SS_STORAGE_IO);
        }
        s_disk.pending = 0u;
        return Disk_Fail(r == SS_TIMEOUT ? SS_STORAGE_TIMEOUT : SS_STORAGE_IO);
    }
    return Disk_Cancel(action, lba, count, SS_STORAGE_TIMEOUT);
}

static DRESULT Disk_Transfer(DWORD start, UINT count, uint8_t *out, const uint8_t *in)
{
    if (count == 0u || count > 128u || start >= CARD_COUNT || count > CARD_COUNT - start ||
        (out == NULL) == (in == NULL))
    {
        return RES_PARERR;
    }
    if (s_disk.active == 0u || s_disk.ready == 0u || s_disk.pending != 0u)
    {
        return RES_NOTRDY;
    }
    uint8_t scratch[CARD_SECTOR * CARD_BATCH];
    while (count != 0u)
    {
        const uint32_t blocks = count < CARD_BATCH ? count : CARD_BATCH;
        const size_t bytes = blocks * CARD_SECTOR;
        if (in != NULL) { memcpy(scratch, in, bytes); }
        const DRESULT result = Disk_Chunk(in != NULL ? SS_MEDIA_PROGRAM : SS_MEDIA_READ,
            CARD_FIRST + start, blocks, scratch);
        if (result != RES_OK) { return result; }
        if (out != NULL)
        {
            memcpy(out, scratch, bytes);
            out += bytes;
        }
        if (in != NULL) { in += bytes; }
        start += blocks;
        count -= blocks;
    }
    return RES_OK;
}

DSTATUS disk_status(BYTE drive)
{
    if (drive != 0u || s_disk.ready == 0u) { return STA_NOINIT; }
    return SS_STORAGE_WRITABLE ? 0u : STA_PROTECT;
}

DSTATUS disk_initialize(BYTE drive)
{
    if (drive != 0u || s_disk.active == 0u || s_disk.failure != SS_STORAGE_OK ||
        s_disk.pending != 0u) { return STA_NOINIT; }
    uint8_t first[CARD_SECTOR];
    if (Disk_Chunk(SS_MEDIA_READ, CARD_FIRST, 1u, first) != RES_OK) { return STA_NOINIT; }
    s_disk.ready = 1u;
    return disk_status(drive);
}

DRESULT disk_read(BYTE drive, BYTE *out, DWORD sector, UINT count)
{
    if (drive != 0u) { return RES_PARERR; }
    return Disk_Transfer(sector, count, out, NULL);
}

DRESULT disk_write(BYTE drive, const BYTE *data, DWORD sector, UINT count)
{
    if (drive != 0u || data == NULL) { return RES_PARERR; }
    if (!SS_STORAGE_WRITABLE) { return RES_WRPRT; }
    return Disk_Transfer(sector, count, NULL, data);
}

DRESULT disk_ioctl(BYTE drive, BYTE cmd, void *param)
{
    if (drive != 0u) { return RES_PARERR; }
    if (s_disk.ready == 0u || s_disk.pending != 0u) { return RES_NOTRDY; }
    /* No deferred writes. PROGRAM returns only after CMD13 reports ready.
     * This is not a guarantee against power loss inside the card. */
    if (cmd == CTRL_SYNC) { return RES_OK; }
    if (param == NULL) { return RES_PARERR; }
    if (cmd == GET_SECTOR_COUNT) { *(DWORD *)param = CARD_COUNT; return RES_OK; }
    if (cmd == GET_SECTOR_SIZE) { *(WORD *)param = CARD_SECTOR; return RES_OK; }
    return RES_PARERR;
}

SsStorageResult ss_service_fat_card_mount(void)
{
    if (s_disk.mounted != 0u) { return SS_STORAGE_STATE; }
    const SsStorageResult start = Disk_Begin();
    if (start != SS_STORAGE_OK) { return start; }
    if (f_mount(&s_disk.fs, "0:", 1u) != FR_OK)
    {
        (void)f_mount(NULL, "0:", 0u);
        s_disk.ready = 0u;
        return Disk_Finish(SS_STORAGE_IO);
    }
    s_disk.mounted = 1u;
    return Disk_Finish(SS_STORAGE_OK);
}

SsStorageResult ss_service_fat_card_unmount(void)
{
    if (s_disk.active != 0u || s_disk.pending != 0u) { return SS_STORAGE_BUSY; }
    if (s_disk.mounted == 0u) { return SS_STORAGE_STATE; }
    if (f_mount(NULL, "0:", 0u) != FR_OK) { return SS_STORAGE_IO; }
    s_disk.mounted = 0u;
    s_disk.ready = 0u;
    return s_disk.failure;
}

SsStorageResult ss_service_fat_card_step(void *unused, SsStoragePhase phase,
    const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES])
{
    (void)unused;
    if (s_disk.failure != SS_STORAGE_OK) { return s_disk.failure; }
    if (s_disk.active != 0u || s_disk.pending != 0u) { return SS_STORAGE_BUSY; }
    if (phase == SS_STORAGE_ABORT) { return SS_STORAGE_OK; }
    if (phase != SS_STORAGE_BEGIN || s_disk.mounted == 0u) { return SS_STORAGE_STATE; }
    const SsStorageResult start = Disk_Begin();
    if (start != SS_STORAGE_OK) { return start; }
    SsMediaNamespace space = {
        .volume = &s_disk.volume, .first = 0u, .count = 1u, .limit = CARD_FILE_LIMIT,
        .writable = SS_STORAGE_WRITABLE
    };
    return Disk_Finish(ss_service_storage_fatfs((void *)&space, op, output));
}
