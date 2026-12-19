#include "ss_kernel.h"

void Clock_Run(void)
{
    volatile SsTick last = 0;
    for (;;)
    {
        last = ss_kernel_time_now();
        (void)last;
        (void)ss_kernel_job_complete();
    }
}
