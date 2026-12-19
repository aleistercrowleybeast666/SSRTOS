/* Each assembly label marks an instruction boundary and emits no opcode.
 * The trace reader pairs labels by address from the individual ELFs. */
#include "ss_app.h"
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

#define BENCH_SAMPLES 32u

#if !SS_SIMULATION
static volatile uint32_t s_bench_finish;
#endif

static _Noreturn void Bench_Finish(uint32_t code)
{
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    s_bench_finish = UINT32_C(0x53530000) | code;
    for (;;)
    {
        (void)ss_kernel_time_sleep(code == 0u ? 1000u : 100u);
    }
#endif
}

void Bench_Receive(void)
{
    for (uint32_t i = 0u; i < BENCH_SAMPLES; ++i)
    {
        SsResult status = ss_comm_notify_wait(100u);
        __asm__ volatile("Bench_WakeEnd:" ::: "memory");
        if (status != SS_OK || ss_comm_notify_take_try() != i + 1u)
        {
            Bench_Finish(1u);
        }
    }
}

void Bench_Run(void)
{
    for (uint32_t i = 0u; i < BENCH_SAMPLES; ++i)
    {
        uint32_t value;
        SsDelivery delivery;
        SsAppStatus app;
        SsResult first;
        SsResult second;

        __asm__ volatile("Bench_SyscallBegin:" ::: "memory");
        value = ss_kernel_thread_id();
        __asm__ volatile("Bench_SyscallEnd:" ::: "memory");
        if (value != 1u)
        {
            Bench_Finish(2u);
        }

        __asm__ volatile("Bench_NotifyBegin:" ::: "memory");
        first = ss_comm_notify_send(1u, i + 1u);
        value = ss_comm_notify_take_try();
        __asm__ volatile("Bench_NotifyEnd:" ::: "memory");
        if (first != SS_OK || value != i + 1u)
        {
            Bench_Finish(3u);
        }

        __asm__ volatile("Bench_SemaphoreBegin:" ::: "memory");
        first = ss_comm_semaphore_give(SS_IPC_PERMIT);
        second = ss_comm_semaphore_take(SS_IPC_PERMIT, 0u);
        __asm__ volatile("Bench_SemaphoreEnd:" ::: "memory");
        if (first != SS_OK || second != SS_OK)
        {
            Bench_Finish(4u);
        }

        __asm__ volatile("Bench_MutexBegin:" ::: "memory");
        first = ss_comm_mutex_lock(SS_IPC_MUTEX, 0u);
        second = ss_comm_mutex_unlock(SS_IPC_MUTEX);
        __asm__ volatile("Bench_MutexEnd:" ::: "memory");
        if (first != SS_OK || second != SS_OK)
        {
            Bench_Finish(5u);
        }

        __asm__ volatile("Bench_QueueBegin:" ::: "memory");
        first = ss_comm_queue_send(SS_IPC_VALUES, i, 0u);
        second = ss_comm_queue_receive(SS_IPC_VALUES, &value, 0u);
        __asm__ volatile("Bench_QueueEnd:" ::: "memory");
        if (first != SS_OK || second != SS_OK || value != i)
        {
            Bench_Finish(6u);
        }

        __asm__ volatile("Bench_StateBegin:" ::: "memory");
        first = ss_app_port_write(SS_PORT_SAMPLE, i, &delivery);
        __asm__ volatile("Bench_StateEnd:" ::: "memory");
        if (first != SS_OK || delivery.delivered != 1u)
        {
            Bench_Finish(7u);
        }

        __asm__ volatile("Bench_BusBegin:" ::: "memory");
        first = ss_app_port_write(SS_PORT_PUBLISH, i, &delivery);
        __asm__ volatile("Bench_BusEnd:" ::: "memory");
        if (first != SS_OK || delivery.delivered != 14u)
        {
            Bench_Finish(8u);
        }

        __asm__ volatile("Bench_WakeBegin:" ::: "memory");
        first = ss_comm_notify_send(0u, i + 1u);
        if (first != SS_OK)
        {
            Bench_Finish(9u);
        }

        __asm__ volatile("Bench_RestartBegin:" ::: "memory");
        first = ss_app_restart(SS_APP_RESPONDER);
        if (first != SS_OK || ss_app_status(SS_APP_RESPONDER, &app) != SS_OK ||
            app.phase != SS_APP_RUNNING || app.generation != i + 2u || app.faults != 0u)
        {
            Bench_Finish(10u);
        }
        __asm__ volatile("Bench_SleepBegin:" ::: "memory");
        first = ss_kernel_time_sleep(1u);
        __asm__ volatile("Bench_SleepEnd:" ::: "memory");
        if (first != SS_OK)
        {
            Bench_Finish(11u);
        }
    }
#if SS_SIMULATION || SS_CYCLE_TRACE
    SsDelivery delivery;
    SsFault fault;
    if (ss_app_port_write(SS_PORT_ENABLE, 1u, &delivery) != SS_OK ||
        ss_kernel_time_sleep(4u * BENCH_SAMPLES + 2u) != SS_OK ||
        ss_app_stop(SS_APP_LIMITER) != SS_OK ||
        ss_kernel_fault_read(0u, &fault) != SS_OK ||
        fault.app != SS_APP_LIMITER || fault.kind != 0x80u || fault.pc == 0u)
    {
        Bench_Finish(12u);
    }
#endif
    __asm__ volatile("Bench_Accept:" ::: "memory");
    Bench_Finish(0u);
}
