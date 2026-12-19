/* Read-only diagnostics for isolated, pin-free development boards.
 * Only this partition publishes SWD data. No pointers cross partitions. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"
#include "stand_plan.h"

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t records;
    uint32_t scenario;
    uint32_t commit;
    SsFault log[5];
} GuardReport;

static volatile GuardReport s_bench_report;

static _Noreturn void Guard_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#else
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

static void Guard_ReadLog(void)
{
    for (uint32_t i = 0u; i < STAND_RECORDS; ++i)
    {
        SsFault f;
        if (ss_kernel_fault_read(i, &f) != SS_OK) { Guard_Fail(10u + i); }
        s_bench_report.log[i] = f;
        s_bench_report.records = i + 1u;
    }
}

#if STAND_SCENARIO == 1
static void Guard_CheckMemory(void)
{
    uint32_t seen = 0u;
    for (uint32_t i = 0u; i < STAND_RECORDS; ++i)
    {
        const volatile SsFault *f = &s_bench_report.log[i];
        SsAppStatus app;
        if (f->app > SS_APP_STACK || f->generation != 1u ||
            ss_app_status((SsId)f->app, &app) != SS_OK ||
            app.phase != SS_APP_STOPPED || app.faults != 1u)
        {
            Guard_Fail(20u + i);
        }
        if (f->app == SS_APP_BOUNDS)
        {
            if (f->kind != 6u || (f->status & (1u << 16)) == 0u || f->pc == 0u)
            {
                Guard_Fail(24u);
            }
        }
        else if (f->app == SS_APP_STACK)
        {
            if (f->kind != 4u || (f->status & 0x12u) == 0u ||
                f->sp < STAND_STACK_BOTTOM - 128u || f->sp >= STAND_STACK_BOTTOM + 128u)
            {
                Guard_Fail(25u);
            }
        }
        else
        {
            const uint32_t address = f->app == SS_APP_PEER_READ ? STAND_PEER_BASE : STAND_KERNEL_BASE;
            if (f->kind != 4u || (f->status & 2u) == 0u ||
                f->address != address || f->pc == 0u)
            {
                Guard_Fail(26u);
            }
        }
        seen |= 1u << f->app;
    }
    if (seen != 15u) { Guard_Fail(27u); }
}
#elif STAND_SCENARIO == 2
static void Guard_CheckDevice(void)
{
    const volatile SsFault *f = &s_bench_report.log[0];
    SsAppStatus app;
    if (f->kind != 4u || (f->status & 2u) == 0u || f->address != STAND_TIMER_COUNTER ||
        f->app != SS_APP_UNTRUSTED || f->pc == 0u ||
        ss_app_status(SS_APP_UNTRUSTED, &app) != SS_OK ||
        app.phase != SS_APP_STOPPED || app.faults != 1u)
    {
        Guard_Fail(30u);
    }
}
#elif STAND_SCENARIO == 3
static void Guard_CheckRecovery(void)
{
    SsAppStatus app;
    SsSample old;
    if (ss_app_status(SS_APP_RECORDER, &app) != SS_OK ||
        app.phase != SS_APP_STOPPED || app.generation != 3u || app.faults != 3u ||
        ss_app_port_read_try(SS_PORT_LAST, &old) != SS_EMPTY)
    {
        Guard_Fail(40u);
    }
    for (uint32_t i = 0u; i < STAND_RECORDS; ++i)
    {
        const volatile SsFault *f = &s_bench_report.log[i];
        if (f->app != SS_APP_RECORDER || f->generation != 3u - i ||
            f->kind != 6u || (f->status & (1u << 16)) == 0u || f->pc == 0u)
        {
            Guard_Fail(41u + i);
        }
    }
}
#elif STAND_SCENARIO == 4
static void Guard_CheckTiming(void)
{
    SsAppStatus app;
    SsBudget budget;
    SsSample sample;
    uint32_t seen = 0u;
    if (ss_app_status(SS_APP_STOP, &app) != SS_OK ||
        app.phase != SS_APP_STOPPED || app.faults != 1u ||
        ss_app_status(SS_APP_RESET, &app) != SS_OK || app.generation != 2u)
    {
        Guard_Fail(50u);
    }
    for (uint32_t i = 0u; i < STAND_RECORDS; ++i)
    {
        const volatile SsFault *f = &s_bench_report.log[i];
        if (f->kind < 0x80u || f->kind > 0x81u || f->pc == 0u) { Guard_Fail(51u); }
        if (f->app == SS_APP_SPIN) { seen |= 1u << (f->kind - 0x80u); }
    }
    if (seen != 3u || ss_kernel_job_complete() != SS_OK ||
        ss_kernel_thread_budget(&budget) != SS_OK ||
        budget.frame_phase < 240u || budget.frame_phase >= 300u || budget.missed_deadlines != 0u)
    {
        Guard_Fail(52u);
    }
    if (ss_app_port_read_try(SS_PORT_RESUMED, &sample) != SS_OK ||
        sample.value != 0x41ae37u || sample.generation != 1u ||
        ss_app_port_read_try(SS_PORT_RETRIED, &sample) != SS_OK ||
        sample.value != 2u || sample.generation != 1u)
    {
        Guard_Fail(53u);
    }
    if (ss_app_status(SS_APP_RESET, &app) != SS_OK || app.generation != 3u ||
        ss_kernel_job_complete() != SS_OK ||
        ss_app_status(SS_APP_RESET, &app) != SS_OK || app.generation != 3u ||
        app.phase != SS_APP_STOPPED || app.faults != 3u)
    {
        Guard_Fail(54u);
    }
}
#else
#error Select one stand scenario
#endif

void Supervisor_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53534731);
    s_bench_report.version = 1u;
    s_bench_report.scenario = STAND_SCENARIO;
    Guard_ReadLog();
#if STAND_SCENARIO == 1
    Guard_CheckMemory();
#elif STAND_SCENARIO == 2
    Guard_CheckDevice();
#elif STAND_SCENARIO == 3
    Guard_CheckRecovery();
#elif STAND_SCENARIO == 4
    Guard_CheckTiming();
#endif
    uint32_t round = 0u;
    for (;;)
    {
        ++round;
#if STAND_SCENARIO != 4
        SsSample sample;
        if (ss_app_port_read_try(SS_PORT_BEAT, &sample) != SS_OK ||
            sample.value != round || sample.generation != 1u)
        {
            Guard_Fail(60u);
        }
#endif
        s_bench_report.rounds = round;
        s_bench_report.ticks = ss_kernel_time_now();
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
#if SS_SIMULATION
        if (round == 2u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_job_complete() != SS_OK) { Guard_Fail(61u); }
    }
}
