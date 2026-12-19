#include "ss_kernel.h"

void Observer_Run(void)
{
    /* Fixed overflow policy lets the publisher exercise saturated queues. */
    for (;;)
    {
        (void)ss_kernel_time_sleep(2000u);
    }
}
