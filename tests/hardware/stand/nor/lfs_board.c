#include "ss_config.h"
#include "ss_kernel.h"
#include "lfs_trial.h"

static volatile NorReport s_bench_report;

void Storage_Run(void)
{
    NorReport report = {.magic = UINT32_C(0x53534e31), .version = 1u,
                        .offset = NOR_BASE, .stage = NOR_STAGE};
    SsResult result = ss_kernel_time_sleep(100u);
    const SsTick start = ss_kernel_time_now();
    if (result == SS_OK) { result = Trial_Run(SS_DEVICE_ARCHIVE, &report); }
    report.elapsed = ss_kernel_time_now() - start;
    report.failure = (uint32_t)result;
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
