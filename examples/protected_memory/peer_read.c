#include "ss_test.h"
#include "ss_kernel.h"

void PeerProbe_Run(void)
{
#if SS_SIMULATION
    /* The first application's private SRAM begins at 0x2001c000. */
    (void)*(volatile const uint32_t *)0x2001c000u;
    ss_arch_simulation_end(2u);
#else
    for (;;)
    {
        if (ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
#endif
}
