#include "ss_config.h"
#include "ss_kernel.h"

/* Watch this application's last release with the debugger. */
static volatile SsTick last_release;

void Client_Run(void)
{
    for (;;)
    {
        last_release = ss_kernel_time_now();
        if (ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
