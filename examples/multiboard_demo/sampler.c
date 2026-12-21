#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_test.h"

typedef struct
{
    uint32_t magic, version, failure, rounds, ticks, writes, reads, commit;
    uint32_t logged, dropped, binary, faults, generation, end_commit;
} SamplerReport;

_Static_assert(sizeof(SamplerReport) == 56u, "SWD layout");
static volatile SamplerReport s_bench_report;

static _Noreturn void Sampler_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#else
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

static void Sampler_Publish(uint32_t round, SsDiagnosticCounters stats[3])
{
    const SsDiagnosticLane log = SS_DIAGNOSTIC_OUT_LOG_INIT;
    const SsDiagnosticLane data = SS_DIAGNOSTIC_OUT_DATA_INIT;
    const SsDiagnosticLane fault = SS_DIAGNOSTIC_OUT_FAULT_INIT;
    const uint8_t sample[4] = {0u, 255u, (uint8_t)round, (uint8_t)~round};
    /* The recorder runs in the next window. A second log must fail
     * immediately, leaving the other two streams usable. */
    if (ss_service_diagnostics_submit_try(log, &stats[0], round, "ok", 2u) != SS_DIAGNOSTIC_OK ||
        ss_service_diagnostics_submit_try(log, &stats[0], round, "dropped", 7u) != SS_DIAGNOSTIC_FULL ||
        ss_service_diagnostics_submit_try(data, &stats[1], round, sample, sizeof(sample)) != SS_DIAGNOSTIC_OK ||
        ss_service_diagnostics_submit_try(fault, &stats[2], round, NULL, 0u) != SS_DIAGNOSTIC_OK)
    {
        Sampler_Fail(2u);
    }
}

static void Sampler_Commit(uint32_t round, const SsDiagnosticCounters stats[3], const SsStorageReply *reply)
{
    if (reply->ticket != round || reply->generation != 1u || reply->length != 4u)
    {
        Sampler_Fail(3u);
    }
    if ((round & 1u) == 0u && (reply->data[0] != 0u || reply->data[1] != 255u ||
        reply->data[2] != (uint8_t)(round - 1u) || reply->data[3] != (uint8_t)~(round - 1u)))
    {
        Sampler_Fail(4u);
    }
    s_bench_report.commit = 0u;
    s_bench_report.end_commit = 0u;
    __asm__ volatile("dmb" ::: "memory");
    s_bench_report.rounds = round;
    s_bench_report.ticks = ss_kernel_time_now();
    s_bench_report.writes = round - round / 2u;
    s_bench_report.reads = round / 2u;
    s_bench_report.logged = stats[0].submitted;
    s_bench_report.dropped = stats[0].dropped_full;
    s_bench_report.binary = stats[1].submitted;
    s_bench_report.faults = stats[2].submitted;
    s_bench_report.generation = reply->generation;
    __asm__ volatile("dmb" ::: "memory");
    s_bench_report.end_commit = round;
    __asm__ volatile("dmb" ::: "memory");
    s_bench_report.commit = round;
}

void Sampler_Run(void)
{
    SsStorageClient client;
    const SsStorageLink link = SS_STORAGE_CLIENT_INIT;
    SsDiagnosticCounters stats[3] = {0};
    s_bench_report.magic = UINT32_C(0x53534d31);
    s_bench_report.version = 1u;
    if (ss_service_storage_open(&client, link) != SS_STORAGE_OK ||
        ss_kernel_job_complete() != SS_OK) { Sampler_Fail(1u); }
    for (uint32_t round = 1u; ; ++round)
    {
        Sampler_Publish(round, stats);
        const SsStorageOp op = {
            .action = (round & 1u) != 0u ? SS_STORAGE_WRITE : SS_STORAGE_READ,
            .file = 0u, .offset = 4u, .length = 4u,
            .data = {0u, 255u, (uint8_t)round, (uint8_t)~round}
        };
        if (ss_service_storage_submit_try(&client, &op) != SS_STORAGE_OK ||
            ss_service_storage_submit_try(&client, &op) != SS_STORAGE_BUSY ||
            ss_kernel_job_complete() != SS_OK)
        {
            Sampler_Fail(5u);
        }
        SsStorageReply reply;
        if (ss_service_storage_collect_try(&client, &reply) != SS_STORAGE_OK) { Sampler_Fail(6u); }
        Sampler_Commit(round, stats, &reply);
#if SS_SIMULATION
        if (round == 16u) { ss_arch_simulation_end(0u); }
#endif
    }
}
