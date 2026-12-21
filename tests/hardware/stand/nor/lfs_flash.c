/* Test-only, single owner, no interrupts or DMA from this controller.
 * The private 03 reader comes from w25q64.c in the same translation unit. */
#include "lfs_trial.h"
#include "ss_kernel.h"

SsResult Flash_ReadBlock(uint32_t offset, uint8_t data[NOR_BLOCK])
{
    if (offset > NOR_BYTES - NOR_BLOCK || offset % NOR_BLOCK != 0u) { return SS_DENIED; }
    return Quad_ReadChunk(0x03u, NOR_BASE + offset, data, NOR_BLOCK);
}

#if NOR_STAGE == 5 || NOR_STAGE == 7
static SsResult Flash_CheckIdle(void)
{
    if ((QUAD_SR & (QUAD_BUSY | QUAD_LEVEL)) != 0u) { return SS_BUSY; }
    if (QUAD_CR != ((63u << 24) | 1u) || QUAD_DCR != ((22u << 16) | (7u << 8)))
    {
        return SS_STATE;
    }
    return SS_OK;
}

static SsResult Flash_WaitComplete(void)
{
    for (uint32_t n = 0u; n < QUAD_POLLS; ++n)
    {
        const uint32_t state = QUAD_SR;
        if ((state & QUAD_TEF) != 0u) { return SS_IO; }
        if ((state & (QUAD_TCF | QUAD_BUSY | QUAD_LEVEL)) == QUAD_TCF)
        {
            QUAD_FCR = QUAD_CLEAR;
            return SS_OK;
        }
    }
    return SS_TIMEOUT;
}

static SsResult Flash_SetLatch(uint32_t enabled)
{
    const SsResult status = Flash_CheckIdle();
    if (status != SS_OK) { return status; }
    QUAD_FCR = QUAD_CLEAR;
    QUAD_CCR = QUAD_INSTRUCTION | (enabled != 0u ? 0x06u : 0x04u);
    return Flash_WaitComplete();
}

static SsResult Flash_RequireLatch(NorReport *report, uint32_t expected)
{
    const SsResult result = Nor_ReadStatus(report);
    if (result != SS_OK) { return result; }
    return report->status1 == expected && report->status2 == 2u && report->status3 == 0x60u ?
           SS_OK : SS_STATE;
}

static SsResult Flash_Arm(NorReport *report)
{
    SsResult status = Flash_RequireLatch(report, 0u);
    if (status == SS_OK) { status = Flash_SetLatch(1u); }
    if (status == SS_OK) { status = Flash_RequireLatch(report, 2u); }
    if (status == SS_OK) { status = Flash_CheckIdle(); }
    return status;
}

static SsResult Flash_WaitReady(NorReport *report)
{
    for (uint32_t i = 0u; i < 800u; ++i)
    {
        SsResult status = Flash_RequireLatch(report, 0u);
        if (status != SS_BUSY) { return status; }
        status = ss_kernel_time_sleep(1u);
        if (status != SS_OK) { return status; }
    }
    return SS_TIMEOUT;
}

static SsResult Flash_Finish(NorReport *report, SsResult status)
{
    if (status == SS_OK) { status = Flash_WaitReady(report); }
    if (status != SS_OK && Nor_ReadStatus(report) == SS_OK && (report->status1 & 2u) != 0u)
    {
        if (Flash_SetLatch(0u) != SS_OK || Flash_RequireLatch(report, 0u) != SS_OK) { return SS_IO; }
    }
    return status;
}

#if NOR_STAGE == 5
SsResult Flash_WriteBlock(NorReport *report, uint32_t offset, const uint8_t data[NOR_BLOCK])
{
    /* The caller checks against the exact plan. Recheck the physical bounds
     * before WREN. Aligned 16-byte writes cannot wrap a 256-byte page. */
    if (offset > NOR_BYTES - NOR_BLOCK || offset % NOR_BLOCK != 0u ||
        report->programs >= 13u || report->erases != 0u) { return SS_DENIED; }
    SsResult status = Flash_Arm(report);
    if (status == SS_OK)
    {
        ++report->programs;
        QUAD_FCR = QUAD_CLEAR;
        QUAD_DLR = NOR_BLOCK - 1u;
        QUAD_CCR = QUAD_INSTRUCTION | QUAD_ADDRESS | QUAD_DATA | 0x02u;
        QUAD_AR = NOR_BASE + offset;
        for (uint32_t i = 0u; i < NOR_BLOCK; ++i) { QUAD_DR = data[i]; }
        status = Flash_WaitComplete();
    }
    return Flash_Finish(report, status);
}
#else
SsResult Flash_EraseSector(NorReport *report, uint32_t offset)
{
    if (report->programs != 0u || report->erases >= 2u || offset != 4096u * report->erases)
    {
        return SS_DENIED;
    }
    SsResult status = Flash_Arm(report);
    if (status == SS_OK)
    {
        ++report->erases;
        QUAD_FCR = QUAD_CLEAR;
        QUAD_CCR = QUAD_INSTRUCTION | QUAD_ADDRESS | 0x20u;
        QUAD_AR = NOR_BASE + offset;
        status = Flash_WaitComplete();
    }
    return Flash_Finish(report, status);
}
#endif
#endif
