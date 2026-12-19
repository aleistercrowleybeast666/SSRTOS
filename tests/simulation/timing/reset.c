#include "ss_kernel.h"
static volatile uint32_t init = 24;
void reset_main(void)
{
    if (init != 24)
    {
        return;
    }
    ++init;
    for (;;)
    {
        __asm__ volatile("nop");
    }
}
