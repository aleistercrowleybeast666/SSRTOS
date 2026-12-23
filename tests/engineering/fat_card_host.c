/* Host-only fixture. Exercise exactly the owner adapter, including private
 * disk callback bounds, without exporting any runtime test entry points. */
#include "ss_fat_card.c"
#include <assert.h>
#include <stdio.h>

static uint8_t s_image[CARD_COUNT * CARD_SECTOR];
static uint8_t s_pending[CARD_BATCH * CARD_SECTOR];
static uint32_t s_code, s_first, s_n, s_reads, s_writes, s_stops, s_jobs, s_progress;
static uint32_t s_wait, s_abort, s_io, s_fault, s_guard, s_batches;
static SsTick s_clock;

SsTick ss_kernel_time_now(void)
{
    const SsTick t = s_clock;
    s_clock += s_wait ? 2500u : 1u;
    return t;
}

SsResult ss_kernel_thread_budget(SsBudget *b)
{
    *b = (SsBudget){.thread_remaining = s_guard ? 1u : 430u, .app_remaining = 446u,
        .frame_phase = 25u};
    return SS_OK;
}

SsResult ss_kernel_job_complete(void)
{
    ++s_jobs;
    s_guard = 0u;
    return SS_OK;
}

SsResult ss_driver_card_try(SsId id, uint32_t command, uint32_t first, uint32_t count, uint8_t *buf)
{
    const uint32_t action = command & 255u;
    assert(id == SS_STORAGE_DEVICE && first >= CARD_FIRST && count > 0u && count <= CARD_BATCH);
    assert(first - CARD_FIRST < CARD_COUNT && count <= CARD_COUNT - (first - CARD_FIRST));
    assert(action == SS_MEDIA_READ || (SS_STORAGE_WRITABLE && action == SS_MEDIA_PROGRAM));
    if (command == action)
    {
        assert(!s_code && ((buf == NULL) == (action == SS_MEDIA_READ)));
        if (buf != NULL) { memcpy(s_pending, buf, count * CARD_SECTOR); }
        s_code = action;
        s_first = first;
        s_n = count;
        s_progress = 0u;
        return SS_WOULD_BLOCK;
    }
    assert(s_code == action && s_first == first && s_n == count);
    if (command & SS_MEDIA_CANCEL)
    {
        assert(buf == NULL);
        ++s_stops;
        if (s_abort != 0u) { return SS_FAULT; }
        s_code = 0u;
        return SS_OK;
    }
    assert((command & SS_MEDIA_POLL) && ((buf != NULL) == (action == SS_MEDIA_READ)));
    if (s_wait || ++s_progress < 3u) { return SS_WOULD_BLOCK; }
    s_code = 0u;
    if (s_fault) { return SS_FAULT; }
    if (s_io) { return SS_IO; }
    uint8_t *ptr = s_image + (first - CARD_FIRST) * CARD_SECTOR;
    if (action == SS_MEDIA_READ)
    {
        memcpy(buf, ptr, count * CARD_SECTOR);
        ++s_reads;
    }
    else
    {
        memcpy(ptr, s_pending, count * CARD_SECTOR);
        ++s_writes;
    }
    if (count > 1u) { ++s_batches; }
    return SS_OK;
}

static void Fixture_BuildVolume(void)
{
    /* Synthetic 256-sector FAT12 superfloppy. File SS000000.BIN occupies
     * cluster 2. No formatter or system volume is linked to the fixture. */
    uint8_t *b = s_image;
    memset(b, 0, sizeof(s_image));
    b[0] = 0xebu;
    b[1] = 0x3cu;
    b[2] = 0x90u;
    memcpy(b + 3u, "SSRTOS  ", 8u);
    b[12] = 2u;
    b[13] = 1u;
    b[14] = 1u;
    b[16] = 2u;
    b[17] = 16u;
    b[20] = 1u;
    b[21] = 0xf8u;
    b[22] = 1u;
    b[24] = 1u;
    b[26] = 1u;
    b[38] = 0x29u;
    memcpy(b + 54u, "FAT12   ", 8u);
    b[510] = 0x55u;
    b[511] = 0xaau;
    b += CARD_SECTOR;
    b[0] = 0xf8u;
    b[1] = b[2] = b[3] = 0xffu;
    b[4] = 15u;
    memcpy(b + CARD_SECTOR, b, CARD_SECTOR);
    b += 2u * CARD_SECTOR;
    memcpy(b, "SS000000BIN", 11u);
    b[11] = 0x20u;
    b[26] = 2u;
    b[28] = 32u;
    memset(b + CARD_SECTOR, 0x5au, 32u);
}

static void Fixture_Range(void)
{
    uint8_t buffer[7u * CARD_SECTOR] = {0u};
    uint8_t original[sizeof(buffer)];
    for (uint32_t i = 0u; i < sizeof(buffer); ++i) { original[i] = (uint8_t)(i * 7u + i / 512u); }
    memcpy(s_image + 128u * CARD_SECTOR, original, sizeof(original));
    assert(Disk_Begin() == SS_STORAGE_OK);
    assert(Disk_Begin() == SS_STORAGE_BUSY);
    assert(ss_service_fat_card_unmount() == SS_STORAGE_BUSY);
    assert(disk_read(0u, buffer, 128u, 7u) == RES_OK);
    assert(memcmp(buffer, original, sizeof(original)) == 0);
    assert(disk_read(0u, buffer, 254u, 3u) == RES_PARERR);
    assert(disk_read(1u, buffer, 0u, 1u) == RES_PARERR);
    assert(disk_read(0u, NULL, 0u, 1u) == RES_PARERR);
    assert(disk_read(0u, buffer, 0u, 0u) == RES_PARERR);
    assert(disk_read(0u, buffer, 0u, 129u) == RES_PARERR);
    assert(disk_read(0u, buffer, UINT32_MAX, 2u) == RES_PARERR);
    assert(disk_write(1u, buffer, 0u, 1u) == RES_PARERR);
    DRESULT result = disk_write(0u, buffer, 192u, 7u);
    assert(result == (SS_STORAGE_WRITABLE ? RES_OK : RES_WRPRT));
    if (SS_STORAGE_WRITABLE)
    {
        assert(memcmp(s_image + 192u * CARD_SECTOR, original, sizeof(original)) == 0);
    }
    DWORD count;
    WORD size;
    assert(disk_ioctl(0u, GET_SECTOR_COUNT, &count) == RES_OK && count == CARD_COUNT);
    assert(disk_ioctl(0u, GET_SECTOR_SIZE, &size) == RES_OK && size == 512u);
    assert(disk_ioctl(0u, CTRL_SYNC, NULL) == RES_OK);
    assert(disk_ioctl(0u, GET_BLOCK_SIZE, &count) == RES_PARERR);
    assert(disk_ioctl(0u, GET_SECTOR_COUNT, NULL) == RES_PARERR);
    assert(Disk_Finish(SS_STORAGE_OK) == SS_STORAGE_OK);
    assert(disk_read(0u, buffer, 0u, 1u) == RES_NOTRDY);
}

static void Fixture_Files(void)
{
    uint8_t out[SS_STORAGE_BYTES] = {0u};
    SsStorageOp op = {.action = SS_STORAGE_READ, .length = 32u};
    assert(ss_service_fat_card_step(NULL, SS_STORAGE_BEGIN, &op, out) == SS_STORAGE_OK);
    for (size_t i = 0u; i < sizeof(out); ++i) { assert(out[i] == 0x5au); }
    op.file = 1u;
    assert(ss_service_fat_card_step(NULL, SS_STORAGE_BEGIN, &op, out) == SS_STORAGE_NOT_FOUND);
    op.file = 0u;
    op.offset = 32u;
    assert(ss_service_fat_card_step(NULL, SS_STORAGE_BEGIN, &op, out) == SS_STORAGE_INVALID);
    op.action = SS_STORAGE_WRITE;
    for (uint32_t i = 0u; i < 48u; ++i)
    {
        op.offset = i * 32u;
        memset(op.data, (int)i, sizeof(op.data));
        const SsStorageResult r = ss_service_fat_card_step(NULL, SS_STORAGE_BEGIN, &op, out);
        assert(r == (SS_STORAGE_WRITABLE ? SS_STORAGE_OK : SS_STORAGE_DENIED));
    }
    assert(ss_service_fat_card_unmount() == SS_STORAGE_OK);
    assert(disk_status(0u) == STA_NOINIT && disk_ioctl(0u, CTRL_SYNC, NULL) == RES_NOTRDY);
    assert(ss_service_fat_card_mount() == SS_STORAGE_OK);
    op.action = SS_STORAGE_READ;
    const uint32_t n = SS_STORAGE_WRITABLE ? 48u : 1u;
    for (uint32_t i = 0u; i < n; ++i)
    {
        op.offset = i * 32u;
        assert(ss_service_fat_card_step(NULL, SS_STORAGE_BEGIN, &op, out) == SS_STORAGE_OK);
        for (size_t k = 0u; k < sizeof(out); ++k)
        {
            assert(out[k] == (SS_STORAGE_WRITABLE ? (uint8_t)i : 0x5au));
        }
    }
    assert(ss_service_fat_card_unmount() == SS_STORAGE_OK);
}

static void Fixture_Failures(void)
{
    for (uint32_t i = 0u; i < 4u; ++i)
    {
        /* An isolated RAM instance per injected failure. Nothing in the
         * actual owner resets the sticky state. */
        memset(&s_disk, 0, sizeof(s_disk));
        s_wait = i < 2u;
        s_abort = i == 1u;
        s_io = i == 2u;
        s_fault = i == 3u;
        s_code = 0u;
        const SsStorageResult expected = i == 0u ? SS_STORAGE_TIMEOUT :
            (i == 2u ? SS_STORAGE_IO : SS_STORAGE_QUARANTINED);
        assert(ss_service_fat_card_mount() == expected);
        assert(disk_status(0u) == STA_NOINIT);
        const uint32_t reads = s_reads;
        assert(ss_service_fat_card_mount() == expected && s_reads == reads);
    }
    assert(s_stops == 2u);
}

int main(void)
{
    Fixture_BuildVolume();
    s_clock = UINT32_MAX - 1u;
    s_guard = 1u;
    assert(ss_service_fat_card_mount() == SS_STORAGE_OK);
    assert(s_jobs == 1u && s_clock < 100u);
    assert(disk_initialize(1u) == STA_NOINIT);
    assert(disk_status(0u) == (SS_STORAGE_WRITABLE ? 0u : STA_PROTECT));
    assert(ss_service_fat_card_mount() == SS_STORAGE_STATE);
    Fixture_Range();
    Fixture_Files();
    assert((s_writes != 0u) == (SS_STORAGE_WRITABLE != 0));
    assert(s_batches >= 2u);
    Fixture_Failures();
    printf("{\"read_chunks\":%u,\"program_chunks\":%u,\"multiblock\":%u,"
           "\"cancel_attempts\":%u,\"guard_yields\":%u,\"remounted_bytes\":%u}\n",
           s_reads, s_writes, s_batches, s_stops, s_jobs, SS_STORAGE_WRITABLE ? 1536u : 32u);
    return 0;
}
