#include "ss_kernel.h"

static volatile uint32_t s_other;

void Other_Run(void)
{
    for (;;) { ++s_other; }
}
