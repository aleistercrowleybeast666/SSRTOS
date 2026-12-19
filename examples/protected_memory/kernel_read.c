#include "ss_test.h"
#include "ss_kernel.h"

void KernelProbe_Run(void)
{
#if SS_SIMULATION
    /* Attempt a read from the kernel region in the emulated address map. */
    (void)*(volatile const uint32_t *)0x20000000u;
    ss_arch_simulation_end(1u);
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
