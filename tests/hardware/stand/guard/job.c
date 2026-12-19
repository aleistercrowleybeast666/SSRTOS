#include "job.h"

void Filter_Run(void)
{
    static uint32_t attempts;
    SsDelivery delivery;
    if (ss_app_port_write(SS_PORT_COUNT, ++attempts, &delivery) != SS_OK) { return; }
    Job_ExceedBudget();
}
