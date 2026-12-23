/* A file request through the bounded queue. Even a write-capable build
 * starts by reading a pre-existing file, never by writing the card. */
#include "ss_services.h"
#include "ss_kernel.h"

typedef struct
{
    uint32_t submitted, successful, errors, first;
} FileReport;
static volatile FileReport s_report;

void Control_Run(void)
{
    const SsStorageLink link = SS_STORAGE_SAMPLES_CLIENT_INIT;
    const SsDiagnosticLane log = SS_RECORD_JOURNAL_LOG_INIT;
    SsStorageClient client = {0};
    SsDiagnosticCounters stats = {0};
    if (ss_service_storage_open(&client, link) != SS_STORAGE_OK) { return; }
    const SsStorageOp read = {.action = SS_STORAGE_READ, .file = 0u, .offset = 0u, .length = 1u};
    for (;;)
    {
        if (client.active != 0u)
        {
            SsStorageReply r;
            const SsStorageResult result = ss_service_storage_collect_try(&client, &r);
            if (result == SS_STORAGE_OK)
            {
                s_report.first = r.data[0];
                ++s_report.successful;
            }
            else if (result != SS_STORAGE_WAIT && result != SS_STORAGE_STALE) { ++s_report.errors; }
        }
        if (client.active == 0u && ss_service_storage_submit_try(&client, &read) == SS_STORAGE_OK)
        {
            ++s_report.submitted;
        }
        const uint32_t progress = s_report.successful;
        (void)ss_service_diagnostics_submit_try(log, &stats, s_report.submitted, &progress, sizeof(progress));
        if (ss_kernel_job_complete() != SS_OK) { return; }
    }
}
