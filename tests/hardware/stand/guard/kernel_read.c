#include "ss_kernel.h"
#include "stand_plan.h"

/* Internal SRAM read must be rejected by the configured MPU. */
void KernelProbe_Run(void)
{
    (void)*(volatile const uint32_t *)STAND_KERNEL_BASE;
}
