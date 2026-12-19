#include "job.h"

void Control_Run(void)
{
    volatile uint32_t frameMarker = 0x41ae37u;
    SsDelivery report;
#if SS_SIMULATION
    /* Exhaust only this thread first. Its lower priority peer uses
     * the remaining six ticks of the same application budget. */
    SsBudget budget;
    do
    {
        if (ss_kernel_thread_budget(&budget) != SS_OK)
        {
            ss_arch_simulation_end(1u);
        }
    } while (budget.thread_exhaustions == 0u);

    if (frameMarker != 0x41ae37u || budget.thread_exhaustions != 1u ||
        budget.app_exhaustions != 1u || budget.missed_deadlines == 0u ||
        ss_app_port_write(SS_PORT_COUNT, frameMarker, &report) != SS_OK)
    {
        ss_arch_simulation_end(2u);
    }
    Job_ExceedBudget();
#else
    while (ss_app_port_write(SS_PORT_COUNT, frameMarker, &report) == SS_OK &&
           ss_kernel_job_complete() == SS_OK)
    {
        ++frameMarker;
    }
#endif
}

void Control_Background(void)
{
#if SS_SIMULATION
    Job_ExceedBudget();
#else
    Job_RunPeriodic();
#endif
}
