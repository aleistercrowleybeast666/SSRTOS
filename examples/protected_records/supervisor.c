#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"
#include "records.h"

_Static_assert(SS_RECORD_BYTES_FEED == sizeof(Telemetry) && SS_RECORD_VERSION_FEED == 3u,
               "Supervisor wire contract");

typedef struct
{
    uint32_t magic, version, failure, rounds, ticks, records, scenario, commit;
    SsFault fault;
    uint32_t acknowledged, last_queue, last_state, after_stop, end_commit;
} RecordReport;

_Static_assert(sizeof(RecordReport) == 23u * sizeof(uint32_t), "SWD layout");
static volatile RecordReport s_bench_report;

static _Noreturn void Records_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#else
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

static void Records_CheckFrame(const Telemetry *data, const SsRecordInfo *info, uint32_t round)
{
    if (data->round != round || data->inverse != ~round || info->sequence != round ||
        info->generation != 1u || info->schema_version != 3u)
    {
        Records_Fail(1u);
    }
    for (uint32_t i = 0u; i < 28u; ++i)
    {
        if (data->channels[i] != Telemetry_MakeChannelValue(round, i)) { Records_Fail(2u); }
    }
}

static void Records_CheckPublication(uint32_t round)
{
    SsAppStatus state;
    SsSample word;
    Telemetry data;
    SsRecordInfo info;
    if (ss_app_status(SS_PEER_PUBLISHER, &state) != SS_OK ||
        state.phase != SS_APP_RUNNING || state.faults != 0u || state.generation != 1u)
    {
        Records_Fail(3u);
    }
    /* Test bad lengths, aliasing of outputs, and the scalar API. No failed
     * operation may consume the entry or overwrite either output span. */
    data.round = 0xa5u;
    if (ss_app_port_read_bytes_try(SS_PORT_FEED, &data, sizeof(data) - 1u, &info) != SS_INVALID ||
        ss_app_port_read_bytes_try(SS_PORT_FEED, &data, sizeof(data), (SsRecordInfo *)&data) != SS_DENIED ||
        ss_app_port_read_try(SS_PORT_FEED, &word) != SS_DENIED || data.round != 0xa5u ||
        ss_app_port_wait(SS_PORT_FEED, 0u) != SS_OK ||
        ss_app_port_read_bytes_try(SS_PORT_FEED, &data, sizeof(data), &info) != SS_OK)
    {
        Records_Fail(4u);
    }
    Records_CheckFrame(&data, &info, round);
    s_bench_report.last_queue = data.round;
    const uint32_t low = info.tick_low;
    const uint32_t high = info.tick_high;
    if (ss_app_port_read_bytes_try(SS_PORT_FEED, &data, sizeof(data), &info) != SS_EMPTY)
    {
        Records_Fail(5u);
    }
    for (uint32_t i = 0u; i < 2u; ++i)
    {
        if (ss_app_port_read_bytes_try(SS_PORT_SNAPSHOT, &data, sizeof(data), &info) != SS_OK ||
            info.tick_low != low || info.tick_high != high)
        {
            Records_Fail(6u);
        }
        Records_CheckFrame(&data, &info, round);
        s_bench_report.last_state = data.inverse;
    }
}

static void Records_CheckCandidate(uint32_t round)
{
    SsAppStatus state;
    SsRecordInfo info;
    Telemetry reply;
    if (ss_app_status(SS_PEER_CANDIDATE, &state) != SS_OK || state.generation != 1u)
    {
        Records_Fail(7u);
    }
    if (round < 5u)
    {
        if (state.phase != SS_APP_RUNNING || state.faults != 0u ||
            ss_app_port_read_bytes_try(SS_PORT_REPLY, &reply, sizeof(reply), &info) != SS_OK)
        {
            Records_Fail(8u);
        }
        Records_CheckFrame(&reply, &info, round);
        s_bench_report.acknowledged = round;
    }
    else
    {
        SsFault saved;
        if (state.phase != SS_APP_STOPPED || state.faults != 1u ||
            ss_kernel_fault_read(0u, &saved) != SS_OK || saved.app != SS_PEER_CANDIDATE ||
            saved.thread != 1u || saved.generation != 1u || saved.kind != 6u ||
            (saved.status & 0x10000u) == 0u || saved.tick < 260u || saved.tick >= 280u)
        {
            Records_Fail(9u);
        }
        if (round == 5u)
        {
            s_bench_report.fault = saved;
            s_bench_report.records = 1u;
        }
    }
    if (ss_app_port_read_bytes_try(SS_PORT_REPLY, &reply, sizeof(reply), &info) != SS_EMPTY)
    {
        Records_Fail(10u);
    }
}

void Supervisor_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53534734);
    s_bench_report.version = 4u;
    s_bench_report.scenario = 7u;
    for (uint32_t round = 1u; ; ++round)
    {
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        Records_CheckPublication(round);
        Records_CheckCandidate(round);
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
        if (ss_kernel_job_complete() != SS_OK) { Records_Fail(11u); }
    }
}
