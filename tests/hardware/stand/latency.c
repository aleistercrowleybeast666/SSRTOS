/* Privileged, non-MPU timing fixture. Read the existing SysTick down-counter
 * without changing it or any core trace unit. No GPIO or external devices. */
#include "ss_comm.h"
#include "ss_kernel.h"
#include "ss_test.h"
#include <stdatomic.h>

enum { LATENCY_ROUNDS = 256 };

typedef struct
{
    uint32_t tick;
    uint32_t gap;
    uint32_t wake;
    uint32_t notify;
} LatencyRow;

typedef struct
{
    uint32_t magic;
    uint32_t failure;
    uint32_t period;
    uint32_t first;
    uint32_t count;
    uint32_t complete;
    LatencyRow samples[LATENCY_ROUNDS];
} LatencyReport;

static volatile LatencyReport s_latency;
static atomic_uint s_request;
static atomic_uint s_gap;
static atomic_uint s_send;

static inline uint32_t Latency_ReadClock(void)
{
    /* CVR has no read-to-clear side effect. Avoid reading CSR. */
    return *(volatile const uint32_t *)UINT32_C(0xe000e018);
}

static _Noreturn void Latency_Park(uint32_t error)
{
    s_latency.failure = error;
#if SS_SIMULATION
    ss_arch_simulation_end(error);
#else
    for (;;) { (void)ss_kernel_time_sleep(30000u); }
#endif
}

void Latency_Work(void)
{
    for (uint32_t n = 1u; n <= LATENCY_ROUNDS; ++n)
    {
        uint32_t previous = Latency_ReadClock();
        const uint32_t period = s_latency.period;
        uint32_t longest = 0u;
        uint32_t rolled = 0u;
        while (atomic_load_explicit(&s_request, memory_order_acquire) != n)
        {
            const uint32_t current = Latency_ReadClock();
            /* Rollover can be observed just before exception entry. Keep
             * looking until half a period past the first boundary. */
            const uint32_t interval = current > previous ?
                period + previous - current : previous - current;
            if (interval > longest) { longest = interval; }
            if (current > previous) { rolled = 1u; }
            if (rolled != 0u && current <= period / 2u)
            {
                atomic_store_explicit(&s_gap, longest, memory_order_release);
                break;
            }
            previous = current;
        }
        while (atomic_load_explicit(&s_request, memory_order_acquire) != n) { }
        atomic_store_explicit(&s_send, Latency_ReadClock(), memory_order_release);
        if (ss_comm_notify_send(0u, n) != SS_OK) { Latency_Park(1u); }
    }
    for (;;) { (void)ss_kernel_time_sleep(30000u); }
}

void Latency_Run(void)
{
    s_latency.magic = UINT32_C(0x53534c32);
    s_latency.period = *(volatile const uint32_t *)UINT32_C(0xe000e014) + 1u;
    s_latency.first = ss_kernel_time_now();
    for (uint32_t n = 1u; n <= LATENCY_ROUNDS; ++n)
    {
        atomic_store_explicit(&s_gap, 0u, memory_order_release);
        if (ss_kernel_time_sleep(2u) != SS_OK) { Latency_Park(2u); }
        const uint32_t wake = s_latency.period - Latency_ReadClock();
        const uint32_t gap = atomic_load_explicit(&s_gap, memory_order_acquire);
        atomic_store_explicit(&s_request, n, memory_order_release);
        if (ss_comm_notify_wait(8u) != SS_OK) { Latency_Park(3u); }
        const uint32_t end = Latency_ReadClock();
        const uint32_t start = atomic_load_explicit(&s_send, memory_order_acquire);
        if (ss_comm_notify_take_try() != n) { Latency_Park(4u); }
        const uint32_t now = ss_kernel_time_now();
#if !SS_SIMULATION
        /* A crossed tick, a missed first rollover or a lost notification
         * invalidates the entire hardware trial. No outlier selection. */
        if (now != s_latency.first + 2u * n) { Latency_Park(5u); }
        if (start <= end || start >= s_latency.period) { Latency_Park(6u); }
        if (gap == 0u || gap >= s_latency.period) { Latency_Park(7u); }
        if (wake == 0u || wake >= s_latency.period) { Latency_Park(8u); }
#endif
        s_latency.samples[n - 1u] = (LatencyRow){ now, gap, wake, start - end };
        s_latency.count = n;
    }
    __asm__ volatile("dmb" ::: "memory");
    s_latency.complete = UINT32_C(0x53530000);
    Latency_Park(0u);
}
