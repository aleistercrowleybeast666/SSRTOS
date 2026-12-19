#include "job.h"

void Retire_Run(void)
{
#if SS_SIMULATION
    Job_ExceedBudget();
#else
    Job_RunPeriodic();
#endif
}
