/* The fast verifier must preempt a lower-priority worker which never yields.
 * SWD samples the last published round. No physical I/O is configured. */
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_test.h"
#include <stdatomic.h>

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
static atomic_uint s_work;
static atomic_uint s_request;

static _Noreturn void Bench_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#else
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}

void Bench_Work(void)
{
    uint32_t done = 0;
    if (ss_kernel_thread_id() != 1u) { Bench_Fail(1); }
    for (;;)
    {
        uint32_t mark = UINT32_C(0xC0000001) ^ done;
#ifdef __ARM_FP
        __asm__ volatile("vmov s16, %0\n vmov s31, %0" : : "r"(mark) : "s16","s31");
#endif
        const unsigned request = atomic_load_explicit(&s_request, memory_order_acquire);
        if (request != done)
        {
            if (ss_comm_mutex_lock(SS_IPC_GUARD, 20u) != SS_OK ||
                ss_comm_queue_send(SS_IPC_STREAM, ~request, 20u) != SS_OK ||
                ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_OK)
            {
                Bench_Fail(2);
            }
            if (ss_comm_semaphore_give(SS_IPC_GO) != SS_OK ||
                ss_comm_event_post(SS_IPC_READY, 3u) != SS_OK ||
                ss_comm_notify_send(0u, 0x55u) != SS_OK)
            {
                Bench_Fail(3);
            }
            done = request;
        }
        atomic_fetch_add_explicit(&s_work, 1u, memory_order_relaxed);
#ifdef __ARM_FP
        uint32_t a, b;
        __asm__ volatile("vmov %0, s16\n vmov %1, s31" : "=r"(a), "=r"(b));
        if (a != mark || b != mark) { Bench_Fail(4); }
#else
        (void)mark;
#endif
    }
}

void Bench_Verify(void)
{
    s_bench_report.magic = UINT32_C(0x53534331);
    s_bench_report.version = 1u;
    if (ss_kernel_thread_id() != 0u) { Bench_Fail(5); }
    if (ss_comm_notify_wait(2u) != SS_TIMEOUT) { Bench_Fail(6); }
    for (uint32_t n = 1u; ; ++n)
    {
        const uint32_t before = atomic_load_explicit(&s_work, memory_order_relaxed);
        const SsTick start = ss_kernel_time_now();
        register uint32_t x __asm__("r4") = n;
        register uint32_t y __asm__("r8") = ~n;
        register uint32_t z __asm__("r10") = n ^ UINT32_C(0x87654321);
        __asm__ volatile("" : "+r"(x), "+r"(y), "+r"(z));
#ifdef __ARM_FP
        __asm__ volatile("vmov s16, %0\n vmov s31, %1" : : "r"(x), "r"(y) : "s16","s31");
#endif
        if (ss_kernel_time_sleep(3u) != SS_OK) { Bench_Fail(7); }
        __asm__ volatile("" : "+r"(x), "+r"(y), "+r"(z));
        if (x != n || y != ~n || z != (n ^ UINT32_C(0x87654321))) { Bench_Fail(8); }
#ifdef __ARM_FP
        uint32_t a, b;
        __asm__ volatile("vmov %0, s16\n vmov %1, s31" : "=r"(a), "=r"(b));
        if (a != n || b != ~n) { Bench_Fail(9); }
#endif
        const uint32_t after = atomic_load_explicit(&s_work, memory_order_relaxed);
        if (after == before || ss_kernel_time_now() - start < 3u) { Bench_Fail(10); }
        atomic_store_explicit(&s_request, n, memory_order_release);
        uint32_t response = 0u;
        if (ss_comm_queue_receive(SS_IPC_STREAM, &response, 20u) != SS_OK || response != ~n)
        {
            Bench_Fail(11);
        }
        if (ss_comm_mutex_lock(SS_IPC_GUARD, 20u) != SS_OK ||
            ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_OK ||
            ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_OK ||
            ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_OK)
        {
            Bench_Fail(12);
        }
        if (ss_comm_semaphore_take(SS_IPC_GO, 20u) != SS_OK ||
            ss_comm_event_wait(SS_IPC_READY, 3u, SS_COMM_EVENT_ALL | SS_COMM_EVENT_CONSUME, 20u) != SS_OK ||
            ss_comm_notify_wait(20u) != SS_OK || ss_comm_notify_take_try() != 0x55u ||
            ss_comm_notify_take_try() != 0u)
        {
            Bench_Fail(13);
        }
        s_bench_report.rounds = n;
        s_bench_report.ticks = ss_kernel_time_now();
        s_bench_report.work = after;
#ifdef __ARM_FP
        s_bench_report.checks = 0xffu;
#else
        s_bench_report.checks = 0xfbu;
#endif
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = n;
#if SS_SIMULATION
        if (n == 256u) { ss_arch_simulation_end(0); }
#endif
    }
}
