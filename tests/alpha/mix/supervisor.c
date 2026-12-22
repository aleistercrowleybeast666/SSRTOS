/* Independent critical task. An expected stop never skips a heartbeat. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_service.h"
#include "mix.h"

typedef struct
{
    uint32_t magic, commit, failure, rounds, tick, restarts, faults, budgets;
    uint32_t pulses, log_overwrites, worker_free, supervisor_free, start_late;
    uint32_t job_peak, first_recovery, last_recovery, max_recovery, finished;
    uint32_t count_hz, counts_low, counts_high, syscall_peak, missed, generation;
    SsFault last;
    uint32_t check, end_commit;
} MixReport;
_Static_assert(sizeof(MixReport) == 144u, "mix report ABI");
static volatile MixReport s_mix_report;

static _Noreturn void Supervisor_Fail(uint32_t reason)
{
    s_mix_report.failure = reason;
    Mix_Fail(reason);
}

static void Supervisor_Max(volatile uint32_t *where, uint32_t value)
{
    if (*where < value) { *where = value; }
}

static void Supervisor_Min(volatile uint32_t *where, uint32_t value)
{
    if (*where > value) { *where = value; }
}

static void Supervisor_Pulse(uint32_t n, uint32_t generation)
{
    SsSample sample;
    for (uint32_t i = 0u; i < 3u; ++i)
    {
        if (ss_app_port_read_try(SS_PORT_FEED, &sample) != SS_OK ||
            sample.generation != generation) { Supervisor_Fail(21u + i); }
        if ((i == 0u && sample.value != n) || (i == 1u && sample.value != 1u))
        {
            Supervisor_Fail(24u + i);
        }
    }
    if (sample.value < 512u || sample.value > 8160u) { Supervisor_Fail(26u); }
    Supervisor_Min(&s_mix_report.worker_free, sample.value);
    ++s_mix_report.pulses;
    if (generation > 1u)
    {
        const uint32_t delta = ss_kernel_time_now() - s_mix_report.last.tick;
        if (generation == 2u) { s_mix_report.first_recovery = delta; }
        s_mix_report.last_recovery = delta;
        Supervisor_Max(&s_mix_report.max_recovery, delta);
    }
}

static void Supervisor_Recovery(uint32_t n, uint32_t generation)
{
    SsFault saved;
    const uint32_t kind = (n & 3u) == 2u ? 6u : 128u;
    if (ss_kernel_fault_read(0u, &saved) != SS_OK) { Supervisor_Fail(30u); }
    s_mix_report.last = saved;
    if (saved.app != SS_PEER_WORKER || saved.thread != 0u || saved.generation != generation ||
        saved.kind != kind || saved.tick / 40u != n - 1u || saved.tick % 40u >= 20u)
    {
        Supervisor_Fail(31u);
    }
    if (kind == 6u)
    {
        if (saved.status != 0x10000u) { Supervisor_Fail(32u); }
        ++s_mix_report.faults;
    }
    else { ++s_mix_report.budgets; }
    if (ss_app_start(SS_PEER_WORKER) != SS_OK) { Supervisor_Fail(33u); }
    ++s_mix_report.restarts;
}

static void Supervisor_Check(uint32_t n)
{
    SsAppStatus status;
    SsSample unused;
    if (ss_app_status(SS_PEER_WORKER, &status) != SS_OK) { Supervisor_Fail(40u); }
    s_mix_report.generation = status.generation;
    if (status.generation != (n + 1u) / 2u || status.faults != n / 2u)
    {
        Supervisor_Fail(41u);
    }
    if ((n & 1u) == 0u)
    {
        if (status.phase != SS_APP_STOPPED) { Supervisor_Fail(42u); }
        if (ss_app_port_read_try(SS_PORT_FEED, &unused) != SS_EMPTY) { Supervisor_Fail(43u); }
        Supervisor_Recovery(n, status.generation);
    }
    else
    {
        if (status.phase != SS_APP_RUNNING) { Supervisor_Fail(44u); }
        Supervisor_Pulse(n, status.generation);
    }
    if (ss_app_port_read_try(SS_PORT_FEED, &unused) != SS_EMPTY) { Supervisor_Fail(45u); }
}

static void Supervisor_Log(uint32_t n)
{
    SsRecord last;
    for (uint32_t i = 0u; i < 10u; ++i)
    {
        if (ss_service_log_write(2u, i, n) != SS_OK) { Supervisor_Fail(51u); }
    }
    if (ss_service_log_read(1u, 0u, &last) != SS_OK || last.code != 9u || last.value != n ||
        last.overwritten != 10u * n - 8u) { Supervisor_Fail(52u); }
    s_mix_report.log_overwrites = last.overwritten;
    if (ss_service_log_read(1u, 7u, &last) != SS_OK || last.code != 2u || last.value != n ||
        ss_service_log_read(1u, 8u, &last) != SS_EMPTY) { Supervisor_Fail(53u); }
}

static void Supervisor_Account(uint32_t n, uint32_t begin)
{
    SsBudget budget;
    if (ss_kernel_thread_budget(&budget) != SS_OK || budget.thread_exhaustions != 0u ||
        budget.app_exhaustions != 0u || budget.missed_deadlines != 0u)
    {
        Supervisor_Fail(61u);
    }
    s_mix_report.missed = budget.missed_deadlines;
#ifdef SS_CYCLE_BUDGET
    SsMeter meter;
    if (ss_kernel_thread_meter(&meter) != SS_OK) { Supervisor_Fail(62u); }
    s_mix_report.count_hz = 500u * meter.counts_per_tick;
    s_mix_report.counts_low = meter.thread_counts_low;
    s_mix_report.counts_high = meter.thread_counts_high;
    s_mix_report.syscall_peak = meter.app_peak_svc;
#endif
    const uint32_t end = ss_kernel_time_now();
    const uint32_t window = 40u * (n - 1u) + 20u;
    if (begin - window >= 20u || end - window >= 20u) { Supervisor_Fail(63u); }
    Supervisor_Max(&s_mix_report.start_late, begin - window);
    Supervisor_Max(&s_mix_report.job_peak, end - begin);
    s_mix_report.finished = end;
}

/* Publish the prefix with an independent checksum, then both commits. */
static void Supervisor_Publish(uint32_t n)
{
    const volatile unsigned char *p = (const volatile unsigned char *)&s_mix_report + 8u;
    uint32_t h = 2166136261u;
    for (uint32_t i = 0u; i < 128u; ++i) { h = (h ^ p[i]) * 16777619u; }
    s_mix_report.check = h;
    __asm__ volatile("dmb" ::: "memory");
    s_mix_report.end_commit = n;
    __asm__ volatile("dmb" ::: "memory");
    s_mix_report.commit = n;
}

void Supervisor_Run(void)
{
    s_mix_report.magic = 0x53534d58u;
    s_mix_report.worker_free = 8160u;
    s_mix_report.supervisor_free = 8160u;
    for (uint32_t n = 1u; ; ++n)
    {
        s_mix_report.commit = 0u;
        s_mix_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        const SsTick begin = ss_kernel_time_now();
        s_mix_report.rounds = n;
        s_mix_report.tick = begin;
        Supervisor_Check(n);
        Supervisor_Log(n);
        Supervisor_Min(&s_mix_report.supervisor_free, Mix_StackFree());
        Supervisor_Account(n, begin);
        Supervisor_Publish(n);
#if SS_SIMULATION
        if (n == 17u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_job_complete() != SS_OK) { Supervisor_Fail(64u); }
    }
}
