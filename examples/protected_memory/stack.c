#include "ss_kernel.h"
#include "ss_test.h"

#if SS_SIMULATION
/* Keep touching the descending stack with small, non-tail frames.
 * Do not transplant this probe to a working board. */
__attribute__((noinline)) static uint32_t Stack_Descend(uint32_t depth)
{
    volatile uint32_t marker = depth;
    if (depth == 0u)
    {
        return 0u;
    }
    return Stack_Descend(depth - 1u) + marker;
}
#endif

void Stack_Run(void)
{
#if SS_SIMULATION
    (void)Stack_Descend(256u);
    ss_arch_simulation_end(3u);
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
