#ifndef __SS_CONTEXT_PROBE_H
#define __SS_CONTEXT_PROBE_H

#include "ss_probe.h"
#include "ss_kernel.h"
#include "ss_comm.h"
#include <stdatomic.h>

#define CONTEXT_PREEMPTIONS 256u
static atomic_uint iterations;

/* Force distinct callee-saved integer and optional high FP registers live
 * across a real PendSV. The low-priority loop has no voluntary yield. */
static void Context_CheckSwitch(uint32_t seed, uint32_t sleep)
{
    register uint32_t first __asm__("r4") = seed;
    register uint32_t second __asm__("r8") = ~seed;
    register uint32_t third __asm__("r10") = seed ^ 0x12345678u;
    __asm__ volatile("" : "+r"(first), "+r"(second), "+r"(third));
#ifdef __ARM_FP
    __asm__ volatile("vmov s16,%0\n vmov s31,%1" : : "r"(first), "r"(second) : "s16","s31");
#endif
    if (sleep == 0)
    {
        const uint32_t count = atomic_load(&iterations);
        while (atomic_load(&iterations) - count < 500u)
        {
            atomic_fetch_add(&iterations, 1u);
        }
    }
    else if (ss_kernel_time_sleep(sleep) != SS_OK)
    {
        Probe_Finish(1, "sleep");
    }
    __asm__ volatile("" : "+r"(first), "+r"(second), "+r"(third));
    if (first != seed || second != ~seed || third != (seed ^ 0x12345678u))
    {
        Probe_Finish(2, "R4/R8/R10");
    }
#ifdef __ARM_FP
    uint32_t a, b;
    __asm__ volatile("vmov %0,s16\n vmov %1,s31" : "=r"(a), "=r"(b));
    if (a != seed || b != ~seed)
    {
        Probe_Finish(3, "S16/S31");
    }
#endif
}

static _Noreturn void Context_RunHigh(const char *name)
{
    if (ss_kernel_thread_id() != 0u || ss_comm_notify_wait(50) != SS_OK ||
        ss_comm_notify_take_try() != 0x42u || ss_comm_notify_wait(2) != SS_TIMEOUT)
    {
        Probe_Finish(4, "notify");
    }
    const uint32_t start = ss_kernel_time_now();
    for (unsigned i = 0; i < CONTEXT_PREEMPTIONS; ++i)
    {
        const uint32_t before = atomic_load(&iterations);
        Context_CheckSwitch(0x41820001u + i, 2);
        if (before == atomic_load(&iterations))
        {
            Probe_Finish(5, "low thread did not advance");
        }
    }
    if (ss_kernel_time_now() - start < CONTEXT_PREEMPTIONS * 2u)
    {
        Probe_Finish(6, "system tick");
    }
    Probe_Finish(0, name);
}

static _Noreturn void Context_RunLow(void)
{
    if (ss_kernel_thread_id() != 1u || ss_comm_notify_send(0, 0x42u) != SS_OK)
    {
        Probe_Finish(7, "notify wakeup");
    }
    for (;;)
    {
        Context_CheckSwitch(0xb161337bu, 0);
    }
}
#endif
