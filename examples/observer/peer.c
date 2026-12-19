#include "ss_kernel.h"
#include "ss_service.h"
#include "ss_test.h"

static volatile uint32_t s_work;
static volatile uint32_t s_background;

void Aux_Run(void)
{
    if (ss_service_debug_publish() != SS_DENIED)
    {
#if SS_SIMULATION
        ss_arch_simulation_end(3u);
#else
        ss_kernel_thread_exit();
        return;
#endif
    }
    for (;;)
    {
        ++s_work;
    }
}

void Background_Run(void)
{
    for (;;)
    {
        ++s_background;
    }
}
