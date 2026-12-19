#include "job.h"

void Filter_Run(void)
{
    /* A job restart restores its entry frame and preserves private data.
     * This counter is diagnostic. No external side effects are replayed. */
    static uint32_t attempts;
    SsDelivery report;
    for (;;)
    {
        if (ss_app_port_write(SS_PORT_COUNT, ++attempts, &report) != SS_OK)
        {
            return;
        }
#if SS_SIMULATION
        Job_ExceedBudget();
#else
        if (ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
#endif
    }
}
