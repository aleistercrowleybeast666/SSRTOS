#include "job.h"

void Sampler_Run(void)
{
#if SS_SIMULATION
    static volatile uint32_t initial = 24u;
    if (initial != 24u)
    {
        ss_arch_simulation_end(3u);
    }
    ++initial;
    Job_ExceedBudget();
#else
    Job_RunPeriodic();
#endif
}
