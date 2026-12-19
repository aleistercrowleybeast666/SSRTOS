#include "ss_kernel.h"
static volatile uint32_t initial = 42;
static volatile uint32_t zero;

void defect_main(void)
{
    if (initial != 42 || zero != 0)
    {
        return;
    }
    ++initial;
    ++zero;
    /* Intentional unauthorized kernel read, simulation only. */
    (void)*(volatile uint32_t *)0x20000000u;
}
