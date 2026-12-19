/* Single-domain Armv8-M CPU fixture. Read PSPLIM from Thread mode and
 * keep distinct floating-point patterns live across forced preemptions. */
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_test.h"
#include <stdatomic.h>

#if !defined(__ARM_ARCH_8M_MAIN__) || !defined(__ARM_FP) || defined(__ARM_FEATURE_MVE)
#error This example requires scalar FP on an Armv8-M Mainline profile
#endif

static atomic_uint s_count;
static atomic_uint s_highLimit;

static _Noreturn void Context_Fail(uint32_t code)
{
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    (void)code;
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}

static uint32_t Context_ReadLimit(void)
{
    uint32_t psp;
    uint32_t floor;
    uint32_t mspFloor;
    __asm__ volatile("mrs %0, psp\n mrs %1, psplim\n mrs %2, msplim"
                     : "=r"(psp), "=r"(floor), "=r"(mspFloor));
    if (floor == 0u || (floor & 7u) != 0u || psp <= floor ||
        psp - floor > 1024u - 32u || psp >= mspFloor)
    {
        Context_Fail(1u);
    }
    return floor;
}

static void Context_Exercise(uint32_t value, uint32_t limit, uint32_t delay)
{
    uint32_t a;
    uint32_t b;
    __asm__ volatile("vmov s16, %0\n vmov s31, %1"
                     : : "r"(value), "r"(~value) : "s16", "s31");
    if (delay != 0u)
    {
        if (ss_kernel_time_sleep(delay) != SS_OK) { Context_Fail(2u); }
    }
    else
    {
        for (uint32_t i = 0u; i < 1024u; ++i)
        {
            atomic_fetch_add_explicit(&s_count, 1u, memory_order_relaxed);
        }
    }
    __asm__ volatile("vmov %0, s16\n vmov %1, s31" : "=r"(a), "=r"(b));
    if (a != value || b != ~value || Context_ReadLimit() != limit) { Context_Fail(3u); }
}

void Context_Verify(void)
{
    const uint32_t limit = Context_ReadLimit();
    atomic_store_explicit(&s_highLimit, limit, memory_order_release);
    if (ss_comm_notify_wait(50u) != SS_OK || ss_comm_notify_take_try() != 0x42u)
    {
        Context_Fail(4u);
    }
    for (uint32_t seq = 0u; ; ++seq)
    {
        uint32_t before = atomic_load_explicit(&s_count, memory_order_relaxed);
        Context_Exercise(seq ^ UINT32_C(0x41062600), limit, 2u);
        if (before == atomic_load_explicit(&s_count, memory_order_relaxed)) { Context_Fail(5u); }
#if SS_SIMULATION
        if (seq == 255u) { ss_arch_simulation_end(0u); }
#endif
    }
}

void Context_Work(void)
{
    const uint32_t low = Context_ReadLimit();
    const uint32_t high = atomic_load_explicit(&s_highLimit, memory_order_acquire);
    if (high == 0u || high == low || ss_comm_notify_send(0u, 0x42u) != SS_OK)
    {
        Context_Fail(6u);
    }
    for (uint32_t seq = 0u; ; ++seq)
    {
        Context_Exercise(seq ^ UINT32_C(0x43472c00), low, 0u);
    }
}
