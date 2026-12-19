#include "ss_kernel.h"
#include "ss_test.h"

/* Private progress indicators. Each is written by exactly one thread. */
static volatile uint32_t s_high;
static volatile uint32_t s_low;

void High_Run(void)
{
    for (;;)
    {
        ++s_high;
#if SS_SIMULATION
        if ((s_high & 63u) == 0u && ss_kernel_time_now() >= 1024u)
        {
            SsBudget status;
            if (ss_kernel_thread_budget(&status) != SS_OK ||
                status.missed_deadlines != 128u || status.thread_exhaustions != 128u ||
                status.app_exhaustions != 128u)
            {
                ss_arch_simulation_end(1u);
            }
            ss_arch_simulation_end(0u);
        }
#endif
    }
}

void Low_Run(void)
{
    for (;;) { ++s_low; }
}
