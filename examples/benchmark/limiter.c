#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

void Limiter_Run(void)
{
#if SS_SIMULATION
    if (ss_app_port_wait(SS_PORT_ENABLE, SS_CORE_FOREVER) == SS_OK)
    {
        /* The timer interrupt must suspend this thread on its first tick. */
        for (;;)
        {
            __asm__ volatile("nop");
        }
    }
#else
    for (;;)
    {
        (void)ss_kernel_time_sleep(2000u);
    }
#endif
}
