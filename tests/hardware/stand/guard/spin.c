#include "job.h"

void Control_Run(void)
{
    volatile uint32_t marker = 0x41ae37u;
    SsDelivery report;
    SsBudget budget;
    do
    {
        if (ss_kernel_thread_budget(&budget) != SS_OK) { return; }
    } while (budget.thread_exhaustions == 0u);
    if (marker != 0x41ae37u || budget.thread_exhaustions != 1u ||
        budget.app_exhaustions != 1u || budget.missed_deadlines == 0u ||
        ss_app_port_write(SS_PORT_COUNT, marker, &report) != SS_OK)
    {
        return;
    }
    Job_ExceedBudget();
}

void Control_Background(void)
{
    Job_ExceedBudget();
}
