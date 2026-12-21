#include "ss_config.h"
#include "ss_kernel.h"
#include "w25q64.h"

static volatile NorReport s_bench_report;

static SsResult Storage_CheckSector(NorReport *report)
{
    SsResult status = Nor_Identify(SS_DEVICE_ARCHIVE, report);
    if (status != SS_OK) { return status; }
    status = Nor_ReadStatus(report);
    if (status != SS_OK) { return status; }
    status = Nor_InspectSector(&report->before, &report->bytes_read);
    if (status != SS_OK) { return status; }
    status = Nor_RunAction(report);
    if (status != SS_OK) { return status; }
    status = Nor_ReadStatus(report);
    if (status != SS_OK) { return status; }
    status = Nor_InspectSector(&report->after, &report->bytes_read);
    if (status != SS_OK) { return status; }
    if (report->stage == 0u && report->before != report->after) { return SS_IO; }
    if (report->stage == 1u && report->after != NOR_MARKED) { return SS_IO; }
    if (report->stage == 2u && report->after != NOR_BLANK) { return SS_IO; }
    return SS_OK;
}

void Storage_Run(void)
{
    NorReport report = {.magic = UINT32_C(0x53534e31), .version = 1u, .offset = NOR_BASE};
    SsResult status = ss_kernel_time_sleep(100u);
    SsTick started = ss_kernel_time_now();
    if (status == SS_OK) { status = Storage_CheckSector(&report); }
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
        status = ss_kernel_time_sleep(20u);
        if (status != SS_OK)
        {
            s_bench_report.failure = (uint32_t)status;
            for (;;) { }
        }
    }
}
