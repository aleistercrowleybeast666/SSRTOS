/* Explicitly approved bench command. No generic write or erase API. */
#include "action.h"
#include "ss_kernel.h"

static SsResult Nor_CheckPreconditions(const NorReport *report)
{
    if (report->offset != NOR_BASE || report->bytes_read != NOR_BYTES ||
        report->before != (NOR_STAGE == 1 ? NOR_BLANK : NOR_MARKED) ||
        report->stage != 0u || report->programs != 0u || report->erases != 0u ||
        report->jedec != 0xef4017u || report->signature != 0x50444653u ||
        report->density != 0x03ffffffu || report->parameter != 0xfff920e5u)
    {
        return SS_DENIED;
    }
    return SS_OK;
}

static SsResult Nor_CheckLatch(NorReport *report, uint32_t expected)
{
    const SsResult status = Nor_ReadStatus(report);
    if (status != SS_OK) { return status; }
    if (report->status1 != expected || report->status2 != 2u || report->status3 != 0x60u)
    {
        return SS_STATE;
    }
    return SS_OK;
}

static SsResult Nor_WaitReady(NorReport *report)
{
    for (uint32_t i = 0u; i < 800u; ++i)
    {
        SsResult status = Nor_CheckLatch(report, 0u);
        if (status != SS_BUSY) { return status; }
        status = ss_kernel_time_sleep(1u);
        if (status != SS_OK) { return status; }
    }
    return SS_TIMEOUT;
}

SsResult Nor_RunAction(NorReport *report)
{
    SsResult result = Nor_CheckPreconditions(report);
    if (result != SS_OK) { return result; }
    result = Nor_CheckLatch(report, 0u);
    if (result != SS_OK) { return result; }
    report->stage = NOR_STAGE;
    result = Nor_SetLatch(1u);
    if (result == SS_OK) { result = Nor_CheckLatch(report, 2u); }
    if (result == SS_OK)
    {
        if (NOR_STAGE == 1) { ++report->programs; }
        else { ++report->erases; }
        result = Nor_ChangeSector();
        if (result == SS_OK) { result = Nor_WaitReady(report); }
    }
    /* Never repeat the data command. Disarm only if the bus is usable
     * and the idle part still reports WEL. Preserve the primary error. */
    if (result != SS_OK && Nor_ReadStatus(report) == SS_OK && (report->status1 & 2u) != 0u)
    {
        if (Nor_SetLatch(0u) != SS_OK || Nor_CheckLatch(report, 0u) != SS_OK) { return SS_IO; }
    }
    return result;
}
