#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

void Limiter_Run(void)
{
#if SS_SIMULATION || SS_CYCLE_TRACE
    if (ss_app_port_wait(SS_PORT_ENABLE, SS_CORE_FOREVER) == SS_OK)
    {
        /* A bounded load. The timer must suspend it on the first charged
         * tick. The supervisor stops the application after sampling. */
        for (uint32_t i = 0u; i < 4194304u; ++i)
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
