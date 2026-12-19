#include "ss_kernel.h"
#include "ss_probe.h"

void IdleProbe_Run(void)
{
    SsBudget info;
    for (unsigned i = 0; i < 5; ++i)
    {
        const uint32_t start = ss_kernel_time_now();
        if (ss_kernel_time_sleep(72) != SS_OK || ss_kernel_time_now() - start < 72)
        {
            Probe_Finish(1, "early wake");
        }
        if (ss_kernel_job_complete() != SS_OK || ss_kernel_thread_budget(&info) != SS_OK ||
            info.missed_deadlines != 0 || ss_kernel_time_now() < (i + 1) * 100)
        {
            Probe_Finish(2, "periodic release");
        }
    }
    Probe_Finish(0, "tickless idle periodic releases");
}
