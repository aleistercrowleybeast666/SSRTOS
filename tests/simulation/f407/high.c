/* Exception fixture, built only for simulation. */
#include "ss_kernel.h"
#include "ss_comm.h"
#include <stdatomic.h>

#define PROBE_PATTERN UINT32_C(0x41000007)
#define PROBE_ITERATIONS 128u

static atomic_uint phase;
static atomic_uint loops;

_Noreturn void ss_arch_simulation_end(uint32_t result);

static _Noreturn void Probe_Finish(uint32_t code)
{
    ss_arch_simulation_end(code);
}

void Probe_Busy(void)
{
    /* No syscall and no yield. Only timer preemption can release this loop. */
    while (atomic_load(&phase) == 0)
    {
        atomic_fetch_add(&loops, 1);
    }
}

_Noreturn void Probe_Clobber(void)
{
    const uint32_t value = UINT32_C(0x43000067);
    __asm__ volatile("vmov s16, %0\n vmov s31, %0" : : "r"(value) : "s16", "s31");
    for (;;)
    {
        uint32_t a, b;
        __asm__ volatile("vmov %0, s16\n vmov %1, s31" : "=r"(a), "=r"(b));
        if (a != value || b != value)
        {
            Probe_Finish(5);
        }
        atomic_fetch_add(&loops, 1);
    }
}

void Probe_High(void)
{
    if (ss_kernel_thread_id() != 0 || ss_comm_notify_wait(3) != SS_TIMEOUT ||
        atomic_load(&loops) == 0)
    {
        Probe_Finish(1);
    }
    atomic_store(&phase, 1);
    if (ss_comm_notify_wait(100) != SS_OK || ss_comm_notify_take_try() != 0x41 ||
        ss_comm_notify_take_try() != 0)
    {
        Probe_Finish(2);
    }
    for (unsigned i = 0; i < PROBE_ITERATIONS; ++i)
    {
        const uint32_t value = PROBE_PATTERN + i;
        const uint32_t before = atomic_load(&loops);
        uint32_t a, b;
        __asm__ volatile("vmov s16, %0\n vmov s31, %0" : : "r"(value) : "s16", "s31");
        if (ss_kernel_time_sleep(2) != SS_OK)
        {
            Probe_Finish(3);
        }
        __asm__ volatile("vmov %0, s16\n vmov %1, s31" : "=r"(a), "=r"(b));
        if (before == atomic_load(&loops))
        {
            Probe_Finish(6);
        }
        if (a != value || b != value)
        {
            Probe_Finish(4);
        }
    }
    Probe_Finish(0);
}
