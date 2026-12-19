#ifndef __PROBE_H
#define __PROBE_H

#include "ss_kernel.h"
#include <stdatomic.h>

uint32_t ss_arch_cpu_id(void);
uint32_t ss_arch_ipi_count(void);
#if SS_SIMULATION
_Noreturn void ss_arch_simulation_end(uint32_t code);
#endif

/* One private instance per application, no shared C data between CPUs. */
static _Atomic uint32_t checkCount;

static _Noreturn void Probe_Fail(uint32_t code)
{
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    (void)code;
    for (;;)
    {
        (void)ss_kernel_time_sleep(1000u);
    }
#endif
}

/* Exercise deep window spills, register restoration and zero-overhead
 * loop state. Retain different live values in both threads during IRQs. */
static __attribute__((noinline)) uint32_t Probe_Descend(uint32_t level, uint32_t pattern)
{
    if (level == 0u)
    {
        uint32_t counter = 0u;
        uint32_t returned;
        uint32_t steps = 2400u;
        __asm__ volatile(
            "wfr f3, %2\n"
            "loop %3, 1f\n"
            "addi %0, %0, 1\n"
            "nop\n"
            "1: rfr %1, f3\n"
            : "+&a"(counter), "=a"(returned) : "a"(pattern), "a"(steps) : "f3");
        if (returned != pattern || counter != steps)
        {
            Probe_Fail(0x81u);
        }
        return returned;
    }
    volatile uint32_t guard = pattern ^ level;
    uint32_t nested = Probe_Descend(level - 1u, pattern + level);
    if (guard != (pattern ^ level))
    {
        Probe_Fail(0x82u);
    }
    return nested - level;
}

static _Noreturn void Probe_RunChecks(uint32_t cpu)
{
    uint32_t pattern = 0x41253000u + cpu;
    for (;;)
    {
        if (Probe_Descend(27u, pattern) != pattern)
        {
            Probe_Fail(0x83u);
        }
        ++pattern;
        atomic_fetch_add_explicit(&checkCount, 1u, memory_order_relaxed);
    }
}

#endif
