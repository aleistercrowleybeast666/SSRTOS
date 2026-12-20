#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t records;
    uint32_t scenario;
    uint32_t commit;
    SsFault log[3];
    uint32_t end_commit;
} BudgetReport;

static volatile BudgetReport s_bench_report;

static _Noreturn void Supervisor_Fail(uint32_t error)
{
    s_bench_report.failure = error;
    for (;;) { (void)ss_kernel_job_complete(); }
}

void Supervisor_Run(void)
{
    for (uint32_t round = 1u; ; ++round)
    {
        SsFault events[3];
        for (uint32_t i = 0u; i < 3u; ++i)
        {
            if (ss_kernel_fault_read(i, &events[i]) != SS_OK ||
                events[i].generation != 1u || events[i].status != 0u ||
                events[i].tick / 100u != round - 1u)
            {
                Supervisor_Fail(11u + i);
            }
        }
        if (events[0].kind != 128u || events[0].app != SS_APP_SPINNER ||
            events[0].thread != 2u || events[1].kind != 129u ||
            events[1].app != SS_APP_PAIR || events[1].thread != 1u ||
            events[2].kind != 128u || events[2].app != SS_APP_PAIR ||
            events[2].thread != 0u)
        {
            Supervisor_Fail(14u);
        }
        const uint32_t tick = ss_kernel_time_now();
        if (tick / 100u != round - 1u || tick % 100u < 80u)
        {
            Supervisor_Fail(15u);
        }
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.magic = UINT32_C(0x53535131);
        s_bench_report.version = 1u;
        s_bench_report.rounds = round;
        s_bench_report.ticks = tick;
        s_bench_report.records = 3u;
        s_bench_report.scenario = 8u;
        for (uint32_t i = 0u; i < 3u; ++i) { s_bench_report.log[i] = events[i]; }
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.end_commit = round;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
        if (ss_kernel_job_complete() != SS_OK) { Supervisor_Fail(16u); }
    }
}
