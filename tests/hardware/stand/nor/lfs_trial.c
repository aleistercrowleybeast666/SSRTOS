/* Two erased blocks only. No product or customer data enters this test. */
#include "lfs_trial.h"
#include "lfs_plan.h"
#include <string.h>

static SsResult Trial_CheckMedia(NorReport *report, uint32_t expected)
{
    uint32_t next = 0u;
    for (uint32_t offset = 0u; offset < NOR_BYTES; offset += NOR_BLOCK)
    {
        uint8_t data[NOR_BLOCK];
        const SsResult status = Flash_ReadBlock(offset, data);
        if (status != SS_OK) { return status; }
        report->bytes_read += NOR_BLOCK;
        if (expected == NOR_MARKED && next < NOR_WRITES && offset == s_plan[next].offset)
        {
            if (memcmp(data, s_plan[next].data, sizeof(data)) != 0) { return SS_DENIED; }
            ++next;
            continue;
        }
        for (uint32_t i = 0u; i < NOR_BLOCK; ++i)
        {
            if (data[i] != 0xffu) { return SS_DENIED; }
        }
    }
    return expected == NOR_BLANK || next == NOR_WRITES ? SS_OK : SS_STATE;
}

#if NOR_STAGE == 5 || NOR_STAGE == 6
#include "ss_media.h"
#include "lfs.h"

typedef struct
{
    NorReport *report;
    uint32_t failed;
    uint32_t prepared;
} TrialContext;

static int Trial_Valid(lfs_block_t block, lfs_off_t offset, lfs_size_t size)
{
    return block < 2u && offset < 4096u && size != 0u && size <= 4096u - offset &&
           offset % NOR_BLOCK == 0u && size % NOR_BLOCK == 0u;
}

static int Trial_Stop(TrialContext *state)
{
    state->failed = 1u;
    return LFS_ERR_IO;
}

static int Trial_Read(const struct lfs_config *cfg, lfs_block_t block, lfs_off_t offset,
                      void *buffer, lfs_size_t size)
{
    TrialContext *state = cfg->context;
    uint8_t *data = buffer;
    if (!Trial_Valid(block, offset, size) || state->failed != 0u) { return Trial_Stop(state); }
    for (uint32_t i = 0u; i < size; i += NOR_BLOCK)
    {
        if (Flash_ReadBlock(4096u * block + offset + i, data + i) != SS_OK) { return Trial_Stop(state); }
        state->report->bytes_read += NOR_BLOCK;
    }
    return 0;
}

static int Trial_Program(const struct lfs_config *cfg, lfs_block_t block, lfs_off_t offset,
                         const void *buffer, lfs_size_t size)
{
    TrialContext *state = cfg->context;
#if NOR_STAGE == 5
    const uint8_t *data = buffer;
    if (!Trial_Valid(block, offset, size) || state->failed != 0u || block >= state->prepared)
    {
        return Trial_Stop(state);
    }
    for (uint32_t i = 0u; i < size; i += NOR_BLOCK)
    {
        const uint32_t index = state->report->programs;
        const uint32_t at = 4096u * block + offset + i;
        uint8_t checked[NOR_BLOCK];
        if (index >= NOR_WRITES || s_plan[index].offset != at ||
            memcmp(s_plan[index].data, data + i, NOR_BLOCK) != 0) { return Trial_Stop(state); }
        if (Flash_WriteBlock(state->report, at, data + i) != SS_OK) { return Trial_Stop(state); }
        if (Flash_ReadBlock(at, checked) != SS_OK) { return Trial_Stop(state); }
        state->report->bytes_read += NOR_BLOCK;
        if (memcmp(checked, data + i, NOR_BLOCK) != 0) { return Trial_Stop(state); }
    }
    return 0;
#else
    (void)block; (void)offset; (void)buffer; (void)size;
    return Trial_Stop(state);
#endif
}

static int Trial_Prepare(const struct lfs_config *cfg, lfs_block_t block)
{
    /* Format only after two independent blank checks. Exactly two sequential
     * erase requests are satisfied without sending any physical erase. */
    TrialContext *state = cfg->context;
    if (NOR_STAGE != 5 || state->failed != 0u || block != state->prepared || block >= 2u ||
        state->report->programs != block * 4u) { return Trial_Stop(state); }
    ++state->prepared;
    return 0;
}

static int Trial_Sync(const struct lfs_config *cfg)
{
    TrialContext *state = cfg->context;
    return state->failed == 0u ? 0 : LFS_ERR_IO;
}

static SsResult Trial_Access(struct lfs_config *cfg, uint32_t write)
{
    static uint8_t file_cache[256];
    lfs_t fs = {0};
    SsMediaState media = {.littlefs = &fs, .file_cache = file_cache, .cache_bytes = sizeof(file_cache)};
    SsMediaNamespace volume = {.volume = &media, .count = 1u, .limit = 8u, .writable = write};
    const SsStorageOp op = {.action = write ? SS_STORAGE_WRITE : SS_STORAGE_READ,
                            .length = 8u, .data = {'S','S','R','T','O','S',0x55u,0xaau}};
    uint8_t out[SS_STORAGE_BYTES] = {0};
    if (lfs_mount(&fs, cfg) != 0) { return SS_IO; }
    const SsStorageResult result = ss_service_storage_littlefs(&volume, &op, out);
    if (lfs_unmount(&fs) != 0 || result != SS_STORAGE_OK || media.faulted != 0u) { return SS_IO; }
    return write || memcmp(out, op.data, op.length) == 0 ? SS_OK : SS_IO;
}

static SsResult Trial_Exercise(NorReport *report)
{
    static uint8_t read_buffer[256], program_buffer[256], lookahead[8];
    TrialContext state = {.report = report};
    struct lfs_config cfg = {
        .context = &state,
        .read = Trial_Read, .prog = Trial_Program, .erase = Trial_Prepare, .sync = Trial_Sync,
        .read_size = NOR_BLOCK, .prog_size = NOR_BLOCK, .block_size = 4096u, .block_count = 2u,
        .block_cycles = 100, .cache_size = sizeof(read_buffer), .lookahead_size = sizeof(lookahead),
        .read_buffer = read_buffer, .prog_buffer = program_buffer, .lookahead_buffer = lookahead
    };
#if NOR_STAGE == 5
    lfs_t fs = {0};
    if (lfs_format(&fs, &cfg) != 0 || state.prepared != 2u ||
        Trial_Access(&cfg, 1u) != SS_OK || report->programs != NOR_WRITES) { return SS_IO; }
#endif
    if (Trial_Access(&cfg, 0u) != SS_OK || state.failed != 0u) { return SS_IO; }
    return SS_OK;
}
#elif NOR_STAGE == 7
static SsResult Trial_Exercise(NorReport *report)
{
    const SsResult status = Flash_EraseSector(report, 0u);
    if (status != SS_OK) { return status; }
    return Flash_EraseSector(report, 4096u);
}
#else
static SsResult Trial_Exercise(NorReport *report)
{
    return report->erases == 0u && report->programs == 0u ? SS_OK : SS_DENIED;
}
#endif

static SsResult Trial_CheckStatus(NorReport *report)
{
    const SsResult status = Nor_ReadStatus(report);
    if (status != SS_OK) { return status; }
    return report->status1 == 0u && report->status2 == 2u && report->status3 == 0x60u ?
           SS_OK : SS_STATE;
}

SsResult Trial_Run(SsId device, NorReport *report)
{
    const uint32_t start = (NOR_STAGE == 5 || NOR_STAGE == 8) ? NOR_BLANK : NOR_MARKED;
    const uint32_t finish = (NOR_STAGE == 5 || NOR_STAGE == 6) ? NOR_MARKED : NOR_BLANK;
    if (report->stage != NOR_STAGE || report->offset != NOR_BASE || report->programs != 0u ||
        report->erases != 0u || report->bytes_read != 0u) { return SS_INVALID; }
    SsResult status = Nor_Identify(device, report);
    if (status != SS_OK) { return status; }
    if (report->jedec != 0xef4017u || report->signature != 0x50444653u ||
        report->density != 0x03ffffffu || report->parameter != 0xfff920e5u) { return SS_DENIED; }
    status = Trial_CheckStatus(report);
    if (status == SS_OK) { status = Trial_CheckMedia(report, start); }
    if (status == SS_OK) { status = Trial_CheckMedia(report, start); }
    if (status != SS_OK) { return status; }
    report->before = start;
    status = Trial_Exercise(report);
    if (status == SS_OK) { status = Trial_CheckStatus(report); }
    if (status == SS_OK) { status = Trial_CheckMedia(report, finish); }
    if (status == SS_OK) { report->after = finish; }
    return status;
}
