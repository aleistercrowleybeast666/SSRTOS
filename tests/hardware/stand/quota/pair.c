#include "ss_kernel.h"

/* Equal priorities. The first account can exhaust alone, the second only
 * through their shared application budget. No tick polling or sleep. */
static void Pair_SwitchContinuously(void)
{
    for (;;)
    {
        if (ss_kernel_thread_yield() != SS_OK) { return; }
    }
}

void Pair_Left(void)
{
    Pair_SwitchContinuously();
}

void Pair_Right(void)
{
    Pair_SwitchContinuously();
}
