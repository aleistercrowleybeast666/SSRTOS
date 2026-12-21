/* Run each independently linked board phase against a volatile test device.
 * The host version never opens real hardware. */
#include "lfs_trial.h"
#include "lfs_plan.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint8_t s_bytes[NOR_BYTES];
static uint32_t s_inject, s_commands, s_reads, s_fail_read, s_bad_id, s_dirty;

SsResult Nor_Identify(SsId device, NorReport *report)
{
    assert(device == 1u);
    report->jedec = s_bad_id ? 0u : 0xef4017u;
    report->signature = 0x50444653u;
    report->density = 0x03ffffffu;
    report->parameter = 0xfff920e5u;
    return SS_OK;
}

SsResult Nor_ReadStatus(NorReport *report)
{
    report->status1 = s_dirty;
    report->status2 = 2u;
    report->status3 = 0x60u;
    return SS_OK;
}

SsResult Flash_ReadBlock(uint32_t offset, uint8_t data[NOR_BLOCK])
{
    assert(offset % NOR_BLOCK == 0u && offset <= NOR_BYTES - NOR_BLOCK);
    if (++s_reads == s_fail_read) { return SS_TIMEOUT; }
    memcpy(data, s_bytes + offset, NOR_BLOCK);
    return SS_OK;
}

#if NOR_STAGE == 5
SsResult Flash_WriteBlock(NorReport *report, uint32_t offset, const uint8_t data[NOR_BLOCK])
{
    assert(s_commands < NOR_WRITES && offset == s_plan[s_commands].offset);
    assert(memcmp(s_plan[s_commands].data, data, NOR_BLOCK) == 0);
    for (uint32_t i = 0u; i < NOR_BLOCK; ++i) { assert(s_bytes[offset + i] == 0xffu); }
    ++report->programs;
    if (++s_commands == s_inject) { return SS_TIMEOUT; }
    memcpy(s_bytes + offset, data, NOR_BLOCK);
    return SS_OK;
}
#elif NOR_STAGE == 7
SsResult Flash_EraseSector(NorReport *report, uint32_t offset)
{
    assert(s_commands < 2u && offset == 4096u * s_commands);
    ++report->erases;
    if (++s_commands == s_inject) { return SS_TIMEOUT; }
    memset(s_bytes + offset, 0xff, 4096u);
    return SS_OK;
}
#endif

static void Model_Reset(void)
{
    s_inject = s_commands = s_reads = s_fail_read = s_bad_id = s_dirty = 0u;
    memset(s_bytes, 0xff, sizeof(s_bytes));
    if (NOR_STAGE == 6 || NOR_STAGE == 7)
    {
        for (uint32_t i = 0u; i < NOR_WRITES; ++i)
        {
            memcpy(s_bytes + s_plan[i].offset, s_plan[i].data, NOR_BLOCK);
        }
    }
}

static SsResult Model_Trial(NorReport *report)
{
    *report = (NorReport){.offset = NOR_BASE, .stage = NOR_STAGE};
    return Trial_Run(1u, report);
}

int main(void)
{
    const uint32_t planned = (NOR_STAGE == 5) ? 13u : ((NOR_STAGE == 7) ? 2u : 0u);
    NorReport report;
    Model_Reset();
    s_bad_id = 1u;
    assert(Model_Trial(&report) != SS_OK && s_commands == 0u);
    Model_Reset();
    s_dirty = 2u;
    assert(Model_Trial(&report) != SS_OK && s_commands == 0u);
    for (uint32_t i = 0u; i < 2u; ++i)
    {
        Model_Reset();
        s_bytes[i ? NOR_BYTES - 1u : 0u] ^= 1u;
        assert(Model_Trial(&report) != SS_OK && s_commands == 0u);
        Model_Reset();
        s_fail_read = (i + 1u) * (NOR_BYTES / NOR_BLOCK);
        assert(Model_Trial(&report) != SS_OK && s_commands == 0u);
    }
    for (uint32_t i = 1u; i <= planned; ++i)
    {
        Model_Reset();
        s_inject = i;
        assert(Model_Trial(&report) != SS_OK && s_commands == i);
    }
    Model_Reset();
    assert(Model_Trial(&report) == SS_OK && s_commands == planned);
    printf("PASS littlefs stage %u, read %u, programs %u, erases %u, %u rejection cases\n",
           (unsigned)NOR_STAGE, report.bytes_read, report.programs, report.erases, 6u + planned);
    if (planned != 0u)
    {
        assert(Model_Trial(&report) != SS_OK && s_commands == planned);
    }
    return 0;
}
