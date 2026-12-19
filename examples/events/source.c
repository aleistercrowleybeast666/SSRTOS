/* Simulated sample readiness. No load, pin or physical actuator. */
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_test.h"

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t consumers;
    uint32_t checks;
    uint32_t commit;
} SampleReport;

static volatile SampleReport s_events_report;

static _Noreturn void Sample_Fail(uint32_t code)
{
    s_events_report.failure = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}

static void Sample_CheckQuiet(uint32_t code)
{
    uint32_t ready = 0u;
    if (ss_comm_waitset_wait(SS_IPC_WATCH, &ready, 0u) != SS_WOULD_BLOCK ||
        ready != 0u || ss_comm_semaphore_take(SS_IPC_HANDLED, 0u) != SS_WOULD_BLOCK)
    {
        Sample_Fail(code);
    }
}

static void Sample_Publish(uint32_t round)
{
    if (round % 3u == 0u)
    {
        if (ss_comm_event_post(SS_IPC_RAW, 3u) != SS_OK) { Sample_Fail(2u); }
        return;
    }
    const uint32_t first = round % 3u;
    if (ss_comm_event_post(SS_IPC_RAW, first) != SS_OK ||
        ss_comm_event_post(SS_IPC_RAW, 4u) != SS_OK ||
        ss_comm_event_wait(SS_IPC_PAIR, first, SS_COMM_EVENT_ANY, 0u) != SS_OK ||
        ss_comm_event_wait(SS_IPC_PAIR, 3u, SS_COMM_EVENT_ALL, 0u) != SS_WOULD_BLOCK)
    {
        Sample_Fail(3u);
    }
    Sample_CheckQuiet(4u);
    if (ss_comm_event_post(SS_IPC_RAW, 3u ^ first) != SS_OK) { Sample_Fail(5u); }
}

void Sample_Run(void)
{
    s_events_report.magic = UINT32_C(0x53534556);
    s_events_report.version = 1u;
    if (ss_comm_event_post(SS_IPC_RAW, 0u) != SS_INVALID) { Sample_Fail(1u); }
    for (uint32_t round = 0u; ; ++round)
    {
        Sample_Publish(round);
        if (ss_comm_semaphore_take(SS_IPC_HANDLED, 50u) != SS_OK ||
            ss_comm_semaphore_take(SS_IPC_HANDLED, 50u) != SS_OK ||
            ss_comm_event_post(SS_IPC_PAIR, 8u) != SS_OK)
        {
            Sample_Fail(6u);
        }
        /* Old bits at raw, axis, feedback and pair cannot trigger unrelated links. */
        Sample_CheckQuiet(7u);
        if (ss_comm_event_wait(SS_IPC_PAIR, 11u,
                               SS_COMM_EVENT_ALL | SS_COMM_EVENT_CONSUME, 0u) != SS_OK ||
            ss_comm_event_wait(SS_IPC_PAIR, UINT32_MAX, 0u, 0u) != SS_WOULD_BLOCK)
        {
            Sample_Fail(8u);
        }
        s_events_report.rounds = round + 1u;
        s_events_report.ticks = ss_kernel_time_now();
        s_events_report.consumers = 2u * (round + 1u);
        s_events_report.checks = 0xffu;
        __asm__ volatile("dmb" ::: "memory");
        s_events_report.commit = round + 1u;
#if SS_SIMULATION
        if (round == 299u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_time_sleep(1u) != SS_OK) { Sample_Fail(9u); }
    }
}
