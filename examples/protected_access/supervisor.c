#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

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
    SsFault fault;
    uint32_t acknowledged;
    uint32_t last_queue;
    uint32_t last_state;
    uint32_t after_stop;
    uint32_t end_commit;
} AccessReport;

static volatile AccessReport s_bench_report;

static _Noreturn void Access_Fail(uint32_t code)
{
    s_bench_report.failure = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

static void Access_CheckCandidate(uint32_t round)
{
    SsAppStatus status;
    SsSample audit;
    if (ss_app_status(SS_PEER_CANDIDATE, &status) != SS_OK || status.generation != 1u)
    {
        Access_Fail(1u);
    }
    if (round < 5u)
    {
        if (status.phase != SS_APP_RUNNING || status.faults != 0u ||
            ss_app_port_read_try(SS_PORT_VERDICT, &audit) != SS_OK ||
            audit.value != 9u * round || audit.generation != 1u || audit.sequence != round)
        {
            Access_Fail(2u);
        }
        s_bench_report.acknowledged = audit.value;
    }
    else
    {
        SsFault fault;
        if (status.phase != SS_APP_STOPPED || status.faults != 1u ||
            ss_kernel_fault_read(0u, &fault) != SS_OK ||
            fault.app != SS_PEER_CANDIDATE || fault.generation != 1u ||
            fault.kind != 6u || (fault.status & (1u << 16)) == 0u ||
            fault.tick < 260u || fault.tick >= 280u || fault.pc == 0u)
        {
            Access_Fail(3u);
        }
        if (round == 5u)
        {
            s_bench_report.fault = fault;
            s_bench_report.records = 1u;
        }
    }
    if (ss_app_port_read_try(SS_PORT_VERDICT, &audit) != SS_EMPTY)
    {
        Access_Fail(4u);
    }
}

void Supervisor_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53534732);
    s_bench_report.version = 2u;
    s_bench_report.scenario = 5u;
    for (uint32_t round = 1u; ; ++round)
    {
        SsSample feed;
        SsSample state;
        SsSample extra;
        SsAppStatus publisher;
        if (ss_app_status(SS_PEER_PUBLISHER, &publisher) != SS_OK ||
            publisher.phase != SS_APP_RUNNING || publisher.generation != 1u ||
            publisher.faults != 0u ||
            ss_app_port_read_try(SS_PORT_FEED, &feed) != SS_OK ||
            feed.value != round || feed.sequence != round || feed.generation != 1u ||
            ss_app_port_read_try(SS_PORT_FEED, &extra) != SS_EMPTY)
        {
            Access_Fail(5u);
        }
        if (ss_app_port_read_try(SS_PORT_SNAPSHOT, &state) != SS_OK ||
            state.value != ~round || state.sequence != round || state.generation != 1u ||
            ss_app_port_read_try(SS_PORT_SNAPSHOT, &extra) != SS_OK ||
            extra.value != state.value || extra.sequence != state.sequence ||
            extra.generation != state.generation)
        {
            Access_Fail(6u);
        }
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        Access_CheckCandidate(round);
        s_bench_report.last_queue = feed.value;
        s_bench_report.last_state = state.value;
        s_bench_report.after_stop = round > 5u ? round - 5u : 0u;
        s_bench_report.rounds = round;
        s_bench_report.ticks = ss_kernel_time_now();
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.end_commit = round;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
#if SS_SIMULATION
        if (round == 25u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_job_complete() != SS_OK) { Access_Fail(7u); }
    }
}
