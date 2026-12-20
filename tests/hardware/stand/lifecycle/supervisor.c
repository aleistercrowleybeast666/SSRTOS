#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"
#include "stand_plan.h"
#if STAND_SCENARIO == 9u
#include "ss_driver.h"
#include "dma_evidence.h"
#endif

typedef struct
{
    uint32_t magic, version, failure, rounds, ticks, records, scenario, commit;
    SsFault fault;
    uint32_t paused, resumed, cleaned, generation, pulse;
#if STAND_SCENARIO == 9u
    uint32_t fresh, busy, success, timeouts, held, denied;
#endif
    uint32_t end_commit;
} LifecycleReport;

#if STAND_SCENARIO == 9u
_Static_assert(sizeof(LifecycleReport) == 30u * sizeof(uint32_t), "DMA lifecycle report layout");
#else
_Static_assert(sizeof(LifecycleReport) == 24u * sizeof(uint32_t), "lifecycle report layout");
#endif
static volatile LifecycleReport s_bench_report;

static _Noreturn void Lifecycle_Fail(uint32_t code)
{
    s_bench_report.failure = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

static void Lifecycle_CheckStatus(SsAppPhase phase, uint32_t generation, uint32_t faults)
{
    SsAppStatus status;
    if (ss_app_status(SS_PEER_WORKER, &status) != SS_OK ||
        status.phase != phase || status.generation != generation || status.faults != faults)
    {
        Lifecycle_Fail(11u);
    }
    s_bench_report.generation = generation;
}

static void Lifecycle_CheckEmpty(void)
{
    SsSample unused;
    if (ss_app_port_read_try(SS_PORT_FEED, &unused) != SS_EMPTY)
    {
        Lifecycle_Fail(12u);
    }
}

#if STAND_SCENARIO == 9u
static void Dma_CheckEvidence(uint32_t generation, uint32_t local, uint32_t flags)
{
    uint32_t expected = 0u;
    if (local == 1u) { expected |= EVIDENCE_FRESH; }
    if (generation == 1u && local == 1u) { expected |= EVIDENCE_BUSY; }
    if (generation == 1u && local == 2u) { expected |= EVIDENCE_OK; }
    if (generation == 2u && local == 2u) { expected |= EVIDENCE_OK | EVIDENCE_BUSY; }
    if (generation == 3u && local == 2u) { expected |= EVIDENCE_HELD; }
    if (generation == 4u && local > 1u)
    {
        expected |= (local & 1u) == 0u ? EVIDENCE_TIMEOUT : EVIDENCE_OK;
    }
    if (flags != expected) { Lifecycle_Fail(60u); }
    if ((flags & EVIDENCE_FRESH) != 0u) { ++s_bench_report.fresh; }
    if ((flags & EVIDENCE_BUSY) != 0u) { ++s_bench_report.busy; }
    if ((flags & EVIDENCE_OK) != 0u) { ++s_bench_report.success; }
    if ((flags & EVIDENCE_TIMEOUT) != 0u) { ++s_bench_report.timeouts; }
    if ((flags & EVIDENCE_HELD) != 0u) { ++s_bench_report.held; }
}

static void Dma_CheckDenied(void)
{
    /* The sole configured device is index zero. No grant in this app. */
    uint8_t byte = 0u;
    if (ss_driver_uart_completion_try(0u) != SS_DENIED ||
        ss_driver_uart_transmit_async(0u, &byte, 1u, 10u) != SS_DENIED)
    {
        Lifecycle_Fail(61u);
    }
    ++s_bench_report.denied;
}
#endif

static void Lifecycle_CheckPulse(uint32_t generation, uint32_t expected)
{
    SsSample pulse;
    Lifecycle_CheckStatus(SS_APP_RUNNING, generation, generation == 1u ? 0u : 1u);
    if (ss_app_port_read_try(SS_PORT_FEED, &pulse) != SS_OK ||
        pulse.generation != generation)
    {
        Lifecycle_Fail(13u);
    }
#if STAND_SCENARIO == 9u
    if ((pulse.value & EVIDENCE_FAILED) != 0u) { Lifecycle_Fail(pulse.value); }
    Dma_CheckEvidence(generation, expected, pulse.value & ~EVIDENCE_LOCAL);
    pulse.value &= EVIDENCE_LOCAL;
#endif
    if (pulse.value != expected)
    {
        Lifecycle_Fail(13u);
    }
    Lifecycle_CheckEmpty();
    s_bench_report.pulse = pulse.value;
}

static void Lifecycle_CheckContinuation(uint32_t round)
{
    if (round == 1u)
    {
        Lifecycle_CheckPulse(1u, 1u);
        if (ss_app_start(SS_PEER_WORKER) != SS_STATE ||
            ss_app_pause(SS_PEER_WORKER) != SS_OK) { Lifecycle_Fail(21u); }
    }
    else if (round <= 3u)
    {
        Lifecycle_CheckStatus(SS_APP_PAUSED, 1u, 0u);
        Lifecycle_CheckEmpty();
        if (ss_app_pause(SS_PEER_WORKER) != SS_STATE) { Lifecycle_Fail(22u); }
        ++s_bench_report.paused;
        if (round == 3u && ss_app_resume(SS_PEER_WORKER) != SS_OK)
        {
            Lifecycle_Fail(23u);
        }
    }
    else
    {
        Lifecycle_CheckPulse(1u, round - 2u);
        ++s_bench_report.resumed;
    }
}

static void Lifecycle_CheckFault(void)
{
    SsFault saved;
    Lifecycle_CheckStatus(SS_APP_STOPPED, 1u, 1u);
    Lifecycle_CheckEmpty();
    if (ss_kernel_fault_read(0u, &saved) != SS_OK ||
        saved.kind != 6u || saved.app != SS_PEER_WORKER || saved.generation != 1u ||
        saved.tick < 200u || saved.tick >= 220u || (saved.status & 0x10000u) == 0u)
    {
        Lifecycle_Fail(31u);
    }
    s_bench_report.fault = saved;
    s_bench_report.records = 1u;
    ++s_bench_report.cleaned;
    if (ss_app_resume(SS_PEER_WORKER) != SS_STATE ||
        ss_app_start(SS_PEER_WORKER) != SS_OK) { Lifecycle_Fail(32u); }
}

static void Lifecycle_CheckRebuild(uint32_t round)
{
    switch (round)
    {
    case 7u:
        Lifecycle_CheckPulse(2u, 1u);
        break;
    case 8u:
#if STAND_SCENARIO == 9u
        Lifecycle_CheckPulse(2u, 2u);
#else
        /* Leave the second pulse unread before explicit restart. */
        Lifecycle_CheckStatus(SS_APP_RUNNING, 2u, 1u);
        if (ss_app_port_wait(SS_PORT_FEED, 0u) != SS_OK) { Lifecycle_Fail(44u); }
#endif
        if (ss_app_restart(SS_PEER_WORKER) != SS_OK) { Lifecycle_Fail(41u); }
        Lifecycle_CheckStatus(SS_APP_RUNNING, 3u, 1u);
        Lifecycle_CheckEmpty();
        ++s_bench_report.cleaned;
        break;
    case 9u:
        Lifecycle_CheckPulse(3u, 1u);
        break;
    case 10u:
#if STAND_SCENARIO == 9u
        Lifecycle_CheckPulse(3u, 2u);
#else
        if (ss_app_port_wait(SS_PORT_FEED, 0u) != SS_OK) { Lifecycle_Fail(45u); }
#endif
        if (ss_app_stop(SS_PEER_WORKER) != SS_OK) { Lifecycle_Fail(42u); }
        break;
    case 11u:
        Lifecycle_CheckStatus(SS_APP_STOPPED, 3u, 1u);
        Lifecycle_CheckEmpty();
        ++s_bench_report.cleaned;
        if (ss_app_start(SS_PEER_WORKER) != SS_OK) { Lifecycle_Fail(43u); }
        break;
    default:
        Lifecycle_CheckPulse(4u, round - 11u);
        break;
    }
}

void Supervisor_Run(void)
{
#if STAND_SCENARIO == 9u
    s_bench_report.magic = UINT32_C(0x53534439);
    s_bench_report.version = 1u;
#else
    s_bench_report.magic = UINT32_C(0x53534733);
    s_bench_report.version = 3u;
#endif
    s_bench_report.scenario = STAND_SCENARIO;
    for (uint32_t round = 1u; ; ++round)
    {
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
#if STAND_SCENARIO == 9u
        Dma_CheckDenied();
#endif
        if (round <= 5u) { Lifecycle_CheckContinuation(round); }
        else if (round == 6u) { Lifecycle_CheckFault(); }
        else { Lifecycle_CheckRebuild(round); }
        s_bench_report.rounds = round;
        s_bench_report.ticks = ss_kernel_time_now();
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.end_commit = round;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
#if SS_SIMULATION
        if (round == 25u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_job_complete() != SS_OK) { Lifecycle_Fail(51u); }
    }
}
