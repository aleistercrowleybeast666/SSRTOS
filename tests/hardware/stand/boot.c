/* No pin mux, device API, external clock, UART or semihosting. */
#include "ss_kernel.h"
#include "ss_test.h"

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t work;
    uint32_t checks;
    uint32_t commit;
} BenchReport;

static volatile BenchReport s_bench_report;

void Boot_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53534231);
    s_bench_report.version = 1u;
    uint32_t count = 0;
    for (;;)
    {
        const SsTick start = ss_kernel_time_now();
        if (ss_kernel_thread_id() != 0u || ss_kernel_time_sleep(5u) != SS_OK ||
            ss_kernel_time_now() - start < 5u)
        {
            s_bench_report.failure = 1u;
#if SS_SIMULATION
            ss_arch_simulation_end(1u);
#endif
            for (;;) { }
        }
        ++count;
        s_bench_report.rounds = count;
        s_bench_report.ticks = ss_kernel_time_now();
        s_bench_report.work = count;
        s_bench_report.checks = 1u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = count;
#if SS_SIMULATION
        if (count == 32u) { ss_arch_simulation_end(0); }
#endif
    }
}
