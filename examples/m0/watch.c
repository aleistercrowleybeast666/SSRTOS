/* Single-writer activity counter. Armv6-M doesn't require LDREX/STREX. */
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_test.h"
#include <stdatomic.h>

static atomic_uint s_work;

static _Noreturn void Watch_Fail(uint32_t code)
{
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    (void)code;
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}

static void Watch_CheckFrame(uint32_t seed, uint32_t delay)
{
    register uint32_t a __asm__("r4") = seed;
    register uint32_t b __asm__("r8") = ~seed;
    register uint32_t c __asm__("r11") = seed ^ UINT32_C(0x52a2aa55);
    __asm__ volatile("" : "+r"(a), "+r"(b), "+r"(c));
    if (delay != 0u)
    {
        if (ss_kernel_time_sleep(delay) != SS_OK) { Watch_Fail(1u); }
    }
    else
    {
        uint32_t value = atomic_load_explicit(&s_work, memory_order_relaxed);
        for (unsigned i = 0u; i < 512u; ++i)
        {
            atomic_store_explicit(&s_work, ++value, memory_order_relaxed);
        }
    }
    __asm__ volatile("" : "+r"(a), "+r"(b), "+r"(c));
    if (a != seed || b != ~seed || c != (seed ^ UINT32_C(0x52a2aa55)))
    {
        Watch_Fail(2u);
    }
}

void Watch_Verify(void)
{
    if (ss_kernel_thread_id() != 0u || ss_comm_notify_wait(30u) != SS_OK ||
        ss_comm_notify_take_try() != 0x42u || ss_comm_notify_wait(2u) != SS_TIMEOUT)
    {
        Watch_Fail(3u);
    }
    for (uint32_t i = 0u; ; ++i)
    {
        uint32_t before = atomic_load_explicit(&s_work, memory_order_relaxed);
        SsTick start = ss_kernel_time_now();
        Watch_CheckFrame(i ^ UINT32_C(0xa12beef0), 2u);
        if (before == atomic_load_explicit(&s_work, memory_order_relaxed) ||
            ss_kernel_time_now() - start < 2u)
        {
            Watch_Fail(4u);
        }
#if SS_SIMULATION
        if (i == 255u) { ss_arch_simulation_end(0u); }
#endif
    }
}

void Watch_Work(void)
{
    if (ss_kernel_thread_id() != 1u || ss_comm_notify_send(0u, 0x42u) != SS_OK)
    {
        Watch_Fail(5u);
    }
    for (uint32_t n = 0u; ; ++n) { Watch_CheckFrame(n ^ UINT32_C(0xc673ad57), 0u); }
}
