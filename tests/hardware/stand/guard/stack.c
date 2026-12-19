#include "ss_kernel.h"

/* Bounded depth exercises the dedicated thread's descending stack guard. */
__attribute__((noinline)) static uint32_t Stack_Descend(uint32_t depth)
{
    volatile uint32_t mark = depth;
    if (depth == 0u) { return 0u; }
    return Stack_Descend(depth - 1u) + mark;
}

void Stack_Run(void)
{
    (void)Stack_Descend(256u);
}
