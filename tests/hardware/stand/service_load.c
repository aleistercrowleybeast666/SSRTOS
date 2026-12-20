/* Eight-sample moving average at 250 Hz. No sensors or output pins required. */
#include "ss_kernel.h"
#include "ss_test.h"

typedef struct
{
    uint32_t magic;
    uint32_t failure;
    uint32_t rounds;
    uint32_t started;
    uint32_t finished;
    uint32_t sum;
    uint32_t missed;
    uint32_t commit;
} LoadReport;

static volatile LoadReport s_load_report;

static _Noreturn void Control_Fail(uint32_t code)
{
    s_load_report.failure = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;)
    {
        (void)ss_kernel_time_sleep(1000u);
    }
#endif
}

void Control_Run(void)
{
    uint32_t history[8] = {0u};
    uint32_t total = 0u;
    uint32_t cumulative = 0u;
    s_load_report.magic = UINT32_C(0x53534d31);
    for (uint32_t round = 1u; ; ++round)
    {
        const uint32_t start = ss_kernel_time_now();
        const uint32_t index = (round - 1u) & 7u;
        const uint32_t reading = (101u * round + 17u) & 4095u;
        total = total - history[index] + reading;
        history[index] = reading;
        cumulative += (total + 4u) / 8u;
        SsBudget status;
        if (ss_kernel_thread_budget(&status) != SS_OK || status.missed_deadlines != 0u ||
            status.thread_exhaustions != 0u || status.app_exhaustions != 0u)
        {
            Control_Fail(21u);
        }
        const uint32_t end = ss_kernel_time_now();
        if (start != 4u * (round - 1u) || end != start || status.frame_phase != 0u)
        {
            Control_Fail(22u);
        }
        s_load_report.rounds = round;
        s_load_report.started = start;
        s_load_report.finished = end;
        s_load_report.sum = cumulative;
        s_load_report.missed = status.missed_deadlines;
        __asm__ volatile("dmb" ::: "memory");
        s_load_report.commit = round;
        if (ss_kernel_job_complete() != SS_OK)
        {
            Control_Fail(23u);
        }
    }
}
