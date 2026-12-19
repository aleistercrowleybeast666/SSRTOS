#include "ss_kernel.h"

#define BLINK_HALF_PERIOD_TICKS 500u
static volatile uint32_t heartbeat;

void Blink_Run(void)
{
    /* Reference project leaves all pads untouched until a board is selected. */
    for (;;)
    {
        ++heartbeat;
        if (ss_kernel_time_sleep(BLINK_HALF_PERIOD_TICKS) != SS_OK)
        {
            return;
        }
    }
}
