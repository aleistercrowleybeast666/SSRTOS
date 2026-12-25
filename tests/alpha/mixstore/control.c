#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

#if !SS_SIMULATION
#error "Record mixing tests run in QEMU only"
#endif

static void Control_Restart(uint32_t n, SsDiagnosticCounters *faults)
{
    SsAppStatus status;
    SsFault saved;
    const SsDiagnosticLane lane = SS_RECORD_JOURNAL_FAULT_INIT;
    if (ss_app_status(SS_APP_CARD, &status) != SS_OK ||
        status.phase != SS_APP_STOPPED || ss_kernel_fault_read(0u, &saved) != SS_OK)
    {
        ss_arch_simulation_end(10u);
    }
    if (saved.kind != 6u || saved.app != SS_APP_CARD ||
        saved.generation != 1u + n / 8u || saved.tick / 60u != n - 2u)
    {
        ss_arch_simulation_end(11u);
    }
    if (ss_service_diagnostics_submit_try(lane, faults, n, &saved, sizeof(saved)) != SS_DIAGNOSTIC_OK ||
        ss_app_start(SS_APP_CARD) != SS_OK)
    {
        ss_arch_simulation_end(12u);
    }
}

static void Control_Publish(uint32_t n, SsDiagnosticCounters *logs, SsDiagnosticCounters *data)
{
    const SsDiagnosticLane log = SS_RECORD_JOURNAL_LOG_INIT;
    const SsDiagnosticLane binary = SS_RECORD_JOURNAL_BINARY_INIT;
    uint8_t payload[SS_DIAGNOSTIC_BYTES];
    for (uint32_t i = 0u; i < sizeof(payload); ++i) { payload[i] = (uint8_t)(n + i); }
    for (uint32_t j = 0u; j < 3u; ++j)
    {
        if (ss_service_diagnostics_submit_try(log, logs, n * 4u + j, &n, sizeof(n)) != SS_DIAGNOSTIC_OK)
        {
            ss_arch_simulation_end(13u);
        }
    }
    if (ss_service_diagnostics_submit_try(binary, data, n, payload, sizeof(payload)) != SS_DIAGNOSTIC_OK ||
        ss_service_diagnostics_submit_try(binary, data, n + 200u, payload, sizeof(payload)) != SS_DIAGNOSTIC_FULL)
    {
        ss_arch_simulation_end(14u);
    }
}

static void Control_Collect(SsStorageClient *client, uint32_t *ok, uint32_t *timeouts)
{
    if (client->active != 0u)
    {
        SsStorageReply reply;
        const SsStorageResult r = ss_service_storage_collect_try(client, &reply);
        if (r == SS_STORAGE_OK) { ++*ok; }
        else if (r == SS_STORAGE_TIMEOUT) { ++*timeouts; }
        else if (r != SS_STORAGE_WAIT) { ss_arch_simulation_end(15u); }
    }
}

void Control_Run(void)
{
    const SsStorageLink link = SS_STORAGE_SAMPLES_CLIENT_INIT;
    SsStorageClient client = {0};
    SsDiagnosticCounters logs = {0}, data = {0}, faults = {0};
    uint32_t ok = 0u, timeouts = 0u;
    if (ss_service_storage_open(&client, link) != SS_STORAGE_OK) { ss_arch_simulation_end(16u); }
    for (uint32_t n = 1u; ; ++n)
    {
        SsSample report;
        if (n > 1u && (ss_app_port_read_try(SS_PORT_COUNT, &report) != SS_OK ||
                       report.value != n - 1u))
        {
            ss_arch_simulation_end(17u);
        }
        if (n % 8u == 3u) { Control_Restart(n, &faults); }
        Control_Collect(&client, &ok, &timeouts);
        if (n == 49u)
        {
            if (ok != 29u || timeouts != 6u || client.active != 0u) { ss_arch_simulation_end(18u); }
            if (logs.submitted != 144u || logs.dropped_full != 0u ||
                data.submitted != 48u || data.dropped_full != 48u ||
                faults.submitted != 6u || logs.rejected + data.rejected + faults.rejected != 0u)
            {
                ss_arch_simulation_end(19u);
            }
            ss_arch_simulation_end(0u);
        }
        if (n > 1u && client.active == 0u)
        {
            const SsStorageOp op = {.action = SS_STORAGE_WRITE, .length = 1u, .data = {(uint8_t)n}};
            if (ss_service_storage_submit_try(&client, &op) != SS_STORAGE_OK)
            {
                ss_arch_simulation_end(20u);
            }
        }
        Control_Publish(n, &logs, &data);
        (void)ss_kernel_job_complete();
    }
}
