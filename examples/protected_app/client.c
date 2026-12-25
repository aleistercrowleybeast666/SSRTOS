#include "ss_config.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    for (;;)
    {
        /* Add bounded work here. No device is accessed by default. */
        (void)ss_kernel_time_now();
        if (ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
