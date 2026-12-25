#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

typedef struct
{
    uint32_t magic, commit, rounds, tick, successful, errors, log, faults, copied, end_commit;
} ControlReport;

static volatile ControlReport s_bench_report;

/* Called only from thread mode. The kernel already captured the incident.
 * This sample exports the newest visible incident, not an audit guarantee. */
static void Control_CopyFault(SsDiagnosticCounters *stats, SsFault *last)
{
    const SsDiagnosticLane lane = SS_RECORD_JOURNAL_FAULT_INIT;
    SsFault fault;
    if (ss_kernel_fault_read(0u, &fault) == SS_OK &&
        (last->generation != fault.generation || last->tick != fault.tick ||
         last->app != fault.app || last->kind != fault.kind))
    {
        if (ss_service_diagnostics_submit_try(lane, stats, fault.kind, &fault, sizeof(fault)) ==
            SS_DIAGNOSTIC_OK) { *last = fault; }
    }
}

static void Control_Sample(SsStorageClient *client, uint32_t *success, uint32_t *errors)
{
    if (client->active != 0u)
    {
        SsStorageReply reply;
        const SsStorageResult r = ss_service_storage_collect_try(client, &reply);
        if (r == SS_STORAGE_OK)
        {
            if ((*success & 1u) == 0u || reply.data[0] == (uint8_t)(*success - 1u))
            {
                ++*success;
            }
            else { ++*errors; }
        }
        else if (r != SS_STORAGE_WAIT && r != SS_STORAGE_STALE) { ++*errors; }
    }
    if (client->active == 0u)
    {
        const SsStorageOp op = {
            .action = (*success & 1u) == 0u ? SS_STORAGE_WRITE : SS_STORAGE_READ,
            .file = 0u, .offset = 0u, .length = 1u, .data = {(uint8_t)*success}
        };
        const SsStorageResult r = ss_service_storage_submit_try(client, &op);
        if (r != SS_STORAGE_OK && r != SS_STORAGE_WAIT) { ++*errors; }
    }
}

void Control_Run(void)
{
    const SsStorageLink link = SS_STORAGE_SAMPLES_CLIENT_INIT;
    const SsDiagnosticLane lane = SS_RECORD_JOURNAL_LOG_INIT;
    SsStorageClient client = {0};
    SsDiagnosticCounters logs = {0}, faults = {0};
    SsFault last = {0};
    uint32_t success = 0u, errors = 0u;
    if (ss_service_storage_open(&client, link) != SS_STORAGE_OK) { ++errors; }
    for (uint32_t round = 1u; ; ++round)
    {
        SsSample stored = {0};
        (void)ss_app_port_read_try(SS_PORT_COUNT, &stored);
        Control_CopyFault(&faults, &last);
        Control_Sample(&client, &success, &errors);
        (void)ss_service_diagnostics_submit_try(lane, &logs, round, &success, sizeof(success));
        s_bench_report.commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.magic = UINT32_C(0x53534432);
        s_bench_report.rounds = round;
        s_bench_report.tick = ss_kernel_time_now();
        s_bench_report.successful = success;
        s_bench_report.errors = errors;
        s_bench_report.log = stored.value & UINT32_C(0x00ffffff);
        s_bench_report.faults = stored.value >> 24u;
        s_bench_report.copied = faults.submitted;
        s_bench_report.end_commit = round;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
#if SS_SIMULATION
        if (round == 24u)
        {
            ss_arch_simulation_end(success == 22u && errors == 0u &&
                stored.value == 23u && faults.submitted == 0u ? 0u : 1u);
        }
#endif
        (void)ss_kernel_job_complete();
    }
}
