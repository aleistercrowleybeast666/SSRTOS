#include "controller.h"

typedef struct
{
    uint32_t magic, version, failure, round, tick, checks, generation, commit;
    uint32_t fault_tick, fault_pc, fault_sp, fault_status, fault_return, reuse, latest, tail;
} ControlReport;

/* The SDK deliberately omits device macros for this unprivileged peer.
 * Try both raw slot numbers to check runtime enforcement as well. */
enum { Test_CanSlot = 0u, Test_TimerSlot = 1u };

static volatile ControlReport s_bench_report;

static _Noreturn void Supervisor_Fail(uint32_t error)
{
    s_bench_report.failure = error;
    for (;;) { (void)ss_kernel_job_complete(); }
}

static void Supervisor_Verify(SsAppPhase phase, uint32_t generation, uint32_t faults)
{
    SsAppStatus app;
    if (ss_app_status(SS_PEER_WORKER, &app) != SS_OK || app.phase != phase ||
        app.generation != generation || app.faults != faults) { Supervisor_Fail(1u << 24u); }
    s_bench_report.generation = generation;
}

static void Supervisor_Read(uint32_t round)
{
    SsSample msg;
    uint32_t data;
    if (ss_driver_timer_reset(Test_TimerSlot) != SS_DENIED || ss_driver_timer_run(Test_TimerSlot, 0u) != SS_DENIED ||
        ss_driver_timer_query(Test_TimerSlot, SS_TIMER_RUNNING, &data) != SS_DENIED ||
        ss_driver_can_receive_try(Test_CanSlot, Test_CanId, &data) != SS_DENIED ||
        ss_driver_can_send(Test_CanSlot, Test_CanId, 0u) != SS_DENIED)
    {
        Supervisor_Fail(2u << 24u);
    }
    if (round != 2u && round != 4u && round != 7u)
    {
        const uint32_t gen = round <= 3u ? 1u : (round <= 6u ? round - 3u : 4u);
        Supervisor_Verify(SS_APP_RUNNING, gen, gen == 1u ? 0u : 1u);
        if (ss_app_port_read_try(SS_PORT_FEED, &msg) != SS_OK ||
            msg.generation != gen) { Supervisor_Fail(3u << 24u); }
        if (msg.value != 0u) { Supervisor_Fail(msg.value); }
        if (round > 8u) { ++s_bench_report.reuse; }
    }
    if (ss_app_port_read_try(SS_PORT_FEED, &msg) != SS_EMPTY) { Supervisor_Fail(4u << 24u); }
}

static void Supervisor_RecordFault(void)
{
    SsFault fault;
    Supervisor_Verify(SS_APP_STOPPED, 1u, 1u);
    if (ss_kernel_fault_read(0u, &fault) != SS_OK || fault.app != SS_PEER_WORKER ||
        fault.thread != 0u || fault.kind != 6u || fault.generation != 1u ||
        fault.tick < 120u || fault.tick >= 140u || fault.status != 0x10000u)
    {
        Supervisor_Fail(5u << 24u);
    }
    s_bench_report.fault_tick = fault.tick;
    s_bench_report.fault_pc = fault.pc;
    s_bench_report.fault_sp = fault.sp;
    s_bench_report.fault_status = fault.status;
    s_bench_report.fault_return = fault.exception_return;
}

static void Supervisor_Manage(uint32_t round)
{
    SsResult result = SS_OK;
    switch (round)
    {
    case 1u:
        result = ss_app_pause(SS_PEER_WORKER);
        break;
    case 2u:
        Supervisor_Verify(SS_APP_PAUSED, 1u, 0u);
        result = ss_app_resume(SS_PEER_WORKER);
        break;
    case 4u:
        Supervisor_RecordFault();
        result = ss_app_start(SS_PEER_WORKER);
        break;
    case 5u:
        result = ss_app_restart(SS_PEER_WORKER);
        break;
    case 6u:
        result = ss_app_stop(SS_PEER_WORKER);
        break;
    case 7u:
        Supervisor_Verify(SS_APP_STOPPED, 3u, 1u);
        result = ss_app_start(SS_PEER_WORKER);
        break;
    default:
        break;
    }
    if (result != SS_OK) { Supervisor_Fail(6u << 24u); }
    if (round <= 8u) { s_bench_report.checks |= 1u << (round - 1u); }
}

void Supervisor_Run(void)
{
    s_bench_report.magic = 0x53435431u;
    s_bench_report.version = 1u;
    for (uint32_t round = 1u; ; ++round)
    {
        if (Test_Round() != round) { Supervisor_Fail(7u << 24u); }
        s_bench_report.commit = 0u;
        s_bench_report.latest = round;
        s_bench_report.round = round;
        Supervisor_Read(round);
        Supervisor_Manage(round);
        s_bench_report.tick = ss_kernel_time_now();
        s_bench_report.tail = round;
        s_bench_report.commit = round;
        if (ss_kernel_job_complete() != SS_OK) { Supervisor_Fail(8u << 24u); }
    }
}
