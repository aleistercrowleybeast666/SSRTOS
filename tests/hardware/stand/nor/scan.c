/* Read-only media survey. No raw application data is published. */
#include "ss_config.h"
#include "ss_kernel.h"
#include "quadspi.h"
#include "w25q64.h"

static volatile NorReport s_bench_report;

/* Fast read with one dummy byte, independent of the ordinary 03 reader. */
static SsResult Survey_Read(uint32_t address, uint32_t *occupied)
{
    if (address > 0x800000u - NOR_BLOCK || address % NOR_BLOCK != 0u)
    {
        return SS_INVALID;
    }
    if ((QUAD_SR & (QUAD_BUSY | QUAD_LEVEL)) != 0u) { return SS_BUSY; }
    if (QUAD_CR != ((63u << 24) | 1u) || QUAD_DCR != ((22u << 16) | (7u << 8)))
    {
        return SS_STATE;
    }
    QUAD_FCR = QUAD_CLEAR;
    QUAD_DLR = NOR_BLOCK - 1u;
    QUAD_CCR = QUAD_READ | QUAD_DATA | QUAD_ADDRESS | QUAD_INSTRUCTION | (8u << 18) | 0x0bu;
    QUAD_AR = address;
    for (uint32_t n = 0u; n < QUAD_POLLS; ++n)
    {
        const uint32_t sr = QUAD_SR;
        if ((sr & QUAD_TEF) != 0u) { return SS_IO; }
        if ((sr & QUAD_TCF) == 0u) { continue; }
        if ((sr & QUAD_LEVEL) != (NOR_BLOCK << 8)) { return SS_IO; }
        for (uint32_t i = 0u; i < NOR_BLOCK; ++i)
        {
            if (QUAD_DR != 0xffu) { ++*occupied; }
        }
        /* TCF may precede BUSY falling and the FIFO draining. */
        for (uint32_t j = 0u; j < QUAD_POLLS; ++j)
        {
            if ((QUAD_SR & (QUAD_BUSY | QUAD_LEVEL)) == 0u)
            {
                QUAD_FCR = QUAD_CLEAR;
                return SS_OK;
            }
        }
        return SS_TIMEOUT;
    }
    return SS_TIMEOUT;
}

static SsResult Survey_Inspect(NorReport *report)
{
    SsResult status = Nor_Identify(SS_DEVICE_ARCHIVE, report);
    if (status != SS_OK) { return status; }
    status = Nor_ReadStatus(report);
    if (status != SS_OK) { return status; }
    /* Read the last sector in full, then stop at the first non-ff
     * block of each sector. Only a completely erased sector qualifies. */
    for (uint32_t i = 0u; i <= NOR_BASE / NOR_BYTES; ++i)
    {
        const uint32_t base = NOR_BASE - i * NOR_BYTES;
        uint32_t occupied = 0u;
        for (uint32_t j = 0u; j < NOR_BYTES; j += NOR_BLOCK)
        {
            status = Survey_Read(base + j, &occupied);
            if (status != SS_OK) { return status; }
            report->bytes_read += NOR_BLOCK;
            if (i != 0u && occupied != 0u) { break; }
        }
        if (i == 0u) { report->before = occupied; }
        if (occupied == 0u)
        {
            report->offset = base;
            report->after = i + 1u;
            break;
        }
    }
    return Nor_ReadStatus(report);
}

void Storage_Run(void)
{
    NorReport report = {.magic = UINT32_C(0x53534e31), .version = 1u, .stage = 3u};
    SsResult status = ss_kernel_time_sleep(100u);
    const SsTick started = ss_kernel_time_now();
    if (status == SS_OK) { status = Survey_Inspect(&report); }
    report.elapsed = ss_kernel_time_now() - started;
    report.failure = (uint32_t)status;
    s_bench_report = report;
    for (uint32_t round = 1u; ; ++round)
    {
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.rounds = round;
        s_bench_report.ticks = ss_kernel_time_now();
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.end_commit = round;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
        if (ss_kernel_time_sleep(20u) != SS_OK)
        {
            s_bench_report.failure = UINT32_MAX;
            for (;;) { }
        }
    }
}
