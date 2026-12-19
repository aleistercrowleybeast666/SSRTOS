#include "ss_kernel.h"

static volatile uint32_t seed = 1234u;
static volatile uint32_t visits;

void Responder_Run(void)
{
    if (seed != 1234u || visits != 0u)
    {
        return;
    }
    ++visits;
    ++seed;
    for (;;)
    {
        (void)ss_kernel_time_sleep(2000u);
    }
}
