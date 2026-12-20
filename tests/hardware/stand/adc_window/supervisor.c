/* Verify progress, expiry and the absence of any device grant on this peer. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "stand_plan.h"

typedef struct
{
    uint32_t magic, version, failure, rounds, ticks, records, scenario, commit;
    uint32_t pulse, timeouts, timer_wraps, denied_adc, denied_timer, channel;
    uint32_t raw, minimum, maximum, polls, max_polls, stopped;
    uint32_t peak_svc_counts, counts_per_tick, end_commit;
} AdcWindowReport;

_Static_assert(sizeof(AdcWindowReport) == 23u * sizeof(uint32_t), "ADC window SWD ABI");

static volatile AdcWindowReport s_bench_report;

static _Noreturn void Supervisor_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
    for (;;) { (void)ss_kernel_job_complete(); }
}

static uint32_t Supervisor_ReadWord(void)
{
    SsSample sample;
    if (ss_app_port_read_try(SS_PORT_FEED, &sample) != SS_OK || sample.generation != 1u)
    {
        Supervisor_Fail(101u);
    }
    return sample.value;
}

static void Supervisor_CheckWorker(uint32_t round)
{
    const uint32_t pulse = Supervisor_ReadWord();
    if ((pulse & UINT32_C(0x80000000)) != 0u) { Supervisor_Fail(pulse); }
    if (pulse != round) { Supervisor_Fail(102u); }
    const uint32_t raw = Supervisor_ReadWord();
    const uint32_t polls = Supervisor_ReadWord();
    const uint32_t stopped = Supervisor_ReadWord();
    const uint32_t peak = Supervisor_ReadWord();
    const uint32_t counts = Supervisor_ReadWord();
    SsAppStatus status;
    SsSample unused;
    if (ss_app_port_read_try(SS_PORT_FEED, &unused) != SS_EMPTY ||
        ss_app_status(SS_PEER_WORKER, &status) != SS_OK ||
        status.phase != SS_APP_RUNNING || status.generation != 1u || status.faults != 0u)
    {
        Supervisor_Fail(103u);
    }
    if (raw < 900u || raw > 3200u || polls == 0u || polls > 64u ||
        stopped >= 1000u + 250u * ((round - 1u) % 4u))
    {
        Supervisor_Fail(104u);
    }
    s_bench_report.pulse = pulse;
    s_bench_report.timeouts = pulse - 1u;
    s_bench_report.timer_wraps = pulse - 1u;
    s_bench_report.raw = raw;
    if (raw < s_bench_report.minimum) { s_bench_report.minimum = raw; }
    if (raw > s_bench_report.maximum) { s_bench_report.maximum = raw; }
    s_bench_report.polls = polls;
    if (polls > s_bench_report.max_polls) { s_bench_report.max_polls = polls; }
    s_bench_report.stopped = stopped;
    if (peak > s_bench_report.peak_svc_counts) { s_bench_report.peak_svc_counts = peak; }
    s_bench_report.counts_per_tick = counts;
}

static void Supervisor_CheckDenials(void)
{
    uint32_t value = UINT32_MAX;
    if (ss_driver_adc_read(STAND_ADC_ID, STAND_CHANNEL, &value) != SS_DENIED || value != UINT32_MAX)
    {
        Supervisor_Fail(111u);
    }
    ++s_bench_report.denied_adc;
    if (ss_driver_timer_read(STAND_TIMER_ID, &value) != SS_DENIED ||
        ss_driver_timer_configure(STAND_TIMER_ID, 1000u) != SS_DENIED ||
        ss_driver_timer_run(STAND_TIMER_ID, 0u) != SS_DENIED ||
        ss_driver_timer_reset(STAND_TIMER_ID) != SS_DENIED ||
        ss_driver_pwm_write(STAND_TIMER_ID, 1u, 1u) != SS_DENIED || value != UINT32_MAX)
    {
        Supervisor_Fail(112u);
    }
    ++s_bench_report.denied_timer;
}

void Supervisor_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53534157);
    s_bench_report.version = 1u;
    s_bench_report.scenario = 11u;
    s_bench_report.channel = STAND_CHANNEL;
    s_bench_report.minimum = UINT32_MAX;
    for (uint32_t round = 1u; ; ++round)
    {
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        Supervisor_CheckWorker(round);
        Supervisor_CheckDenials();
        s_bench_report.rounds = round;
        s_bench_report.ticks = ss_kernel_time_now();
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.end_commit = round;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
        if (ss_kernel_job_complete() != SS_OK) { Supervisor_Fail(121u); }
    }
}
