#include "job.h"

static volatile uint32_t s_initial = 24u;

void Sampler_Run(void)
{
    if (s_initial != 24u) { return; }
    ++s_initial;
    Job_ExceedBudget();
}
