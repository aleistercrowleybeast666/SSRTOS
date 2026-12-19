/* Two jobs released together. Check publication order, deadlines, budget
 * snapshots and frame spacing. No device output. All costs are declarations. */
#include "ss_kernel.h"
#include "ss_test.h"
#include <stdatomic.h>

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t sample;
    uint32_t checks;
    uint32_t commit;
} ControlReport;

static volatile ControlReport s_bench_report;
static atomic_uint s_sample;

static _Noreturn void Control_Fail(uint32_t why)
{
    s_bench_report.failure = why;
#if SS_SIMULATION
    ss_arch_simulation_end(why);
#else
    for (;;) { (void)ss_kernel_time_sleep(40u); }
#endif
}

static void Control_CheckBudget(uint32_t deadline)
{
    SsBudget status;
    if (ss_kernel_thread_budget(&status) != SS_OK ||
        status.missed_deadlines != 0u || status.thread_exhaustions != 0u ||
        status.app_exhaustions != 0u || status.frame_phase >= deadline ||
        status.thread_remaining == 0u || status.app_remaining == 0u)
    {
        Control_Fail(deadline);
    }
}

void Sample_Run(void)
{
    for (uint32_t i = 1u; ; ++i)
    {
        Control_CheckBudget(30u);
        atomic_store_explicit(&s_sample, i, memory_order_release);
        if (ss_kernel_job_complete() != SS_OK) { Control_Fail(1u); }
    }
}

void Adjust_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53535231);
    s_bench_report.version = 1u;
    for (uint32_t round = 1u; ; ++round)
    {
        uint32_t value = atomic_load_explicit(&s_sample, memory_order_acquire);
        SsTick now = ss_kernel_time_now();
        if (value != round) { Control_Fail(2u); }
        if (now - (round - 1u) * 40u >= 32u) { Control_Fail(3u); }
        Control_CheckBudget(32u);
        s_bench_report.rounds = round;
        s_bench_report.ticks = now;
        s_bench_report.sample = value;
        s_bench_report.checks = 0x1fu;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
#if SS_SIMULATION
        if (round == 16u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_job_complete() != SS_OK) { Control_Fail(4u); }
    }
}
