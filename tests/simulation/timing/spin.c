#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_config.h"
_Noreturn void ss_arch_simulation_end(uint32_t result);
static volatile uint32_t work;

void spin_main(void)
{
    volatile uint32_t marker = 0x41ae37u;
    SsBudget budget;
    SsDelivery report;
    for (;;)
    {
        for (unsigned i = 0; i < 200; ++i)
        {
            ++work;
        }
        if (ss_kernel_thread_budget(&budget) != SS_OK)
        {
            ss_arch_simulation_end(30);
        }
        if (budget.thread_exhaustions >= 1)
        {
            break;
        }
    }
    if (marker != 0x41ae37u || budget.missed_deadlines == 0 ||
        ss_app_port_write(SS_PORT_COUNT, marker, &report) != SS_OK)
    {
        ss_arch_simulation_end(31);
    }
    for (;;)
    {
        ++work;
    }
}

void spin_peer(void)
{
    /* No voluntary yield. The app budget must stop this lower-priority job. */
    for (;;)
    {
        ++work;
    }
}
