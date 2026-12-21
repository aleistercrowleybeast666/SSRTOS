/* Read-only W25Q64 survey. Only the two blank-sector masks leave the MCU.
 * Build as a single translation unit to reuse the private 03h reader without
 * making arbitrary-address reads part of the demonstration API. */
#include "ss_config.h"
#include "ss_kernel.h"
#include "w25q64.c"

_Static_assert(NOR_BASE == 0u && NOR_BYTES == 8u * 4096u, "survey region");
static volatile NorReport s_bench_report;

static SsResult Survey_ReadMap(uint32_t *mask, uint32_t *total)
{
    uint8_t block[NOR_BLOCK];
    for (uint32_t sector = 0u; sector < 8u; ++sector)
    {
        uint32_t blank = 1u;
        for (uint32_t offset = 0u; offset < 4096u; offset += NOR_BLOCK)
        {
            const uint32_t address = sector * 4096u + offset;
            const SsResult status = Quad_ReadChunk(0x03u, address, block, sizeof(block));
            if (status != SS_OK) { return status; }
            for (uint32_t i = 0u; i < NOR_BLOCK; ++i)
            {
                if (block[i] != 0xffu) { blank = 0u; }
            }
            *total += NOR_BLOCK;
        }
        *mask |= blank << sector;
    }
    return SS_OK;
}

static SsResult Survey_Inspect(NorReport *report)
{
    SsResult status = Nor_Identify(SS_DEVICE_ARCHIVE, report);
    if (status != SS_OK) { return status; }
    status = Nor_ReadStatus(report);
    if (status != SS_OK) { return status; }
    status = Survey_ReadMap(&report->before, &report->bytes_read);
    if (status != SS_OK) { return status; }
    status = Survey_ReadMap(&report->after, &report->bytes_read);
    if (status != SS_OK) { return status; }
    if (report->before != report->after) { return SS_IO; }
    return Nor_ReadStatus(report);
}

void Storage_Run(void)
{
    NorReport report = {.magic = UINT32_C(0x53534e31), .version = 1u, .stage = 4u};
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
