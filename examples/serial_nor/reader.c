#include "ss_services.h"
#include "ss_kernel.h"

/* Inspect these counters in a debugger. No flash data leaves the board. */
static volatile uint32_t s_periods;
static volatile uint32_t s_reads;
static volatile uint32_t s_errors;

void Reader_Run(void)
{
    const SsStorageLink link = SS_STORAGE_SERIAL_CLIENT_INIT;
    SsStorageClient client = {0};
    if (ss_service_storage_open(&client, link) != SS_STORAGE_OK)
    {
        ++s_errors;
        return;
    }
    for (;;)
    {
        ++s_periods;
        if (client.active != 0u)
        {
            SsStorageReply reply;
            const SsStorageResult r = ss_service_storage_collect_try(&client, &reply);
            if (r == SS_STORAGE_OK && reply.length == SS_STORAGE_BYTES)
            {
                ++s_reads;
            }
            else if (r != SS_STORAGE_WAIT && r != SS_STORAGE_STALE)
            {
                ++s_errors;
            }
        }
        else
        {
            const SsStorageOp op = {
                .action = SS_STORAGE_READ, .file = 0u, .offset = 0u, .length = SS_STORAGE_BYTES
            };
            const SsStorageResult r = ss_service_storage_submit_try(&client, &op);
            if (r != SS_STORAGE_OK && r != SS_STORAGE_WAIT) { ++s_errors; }
        }
        (void)ss_kernel_job_complete();
    }
}
