#ifndef __JOB_H
#define __JOB_H
#include "ss_kernel.h"
#include "ss_test.h"
#include "ss_app.h"
#include "ss_config.h"

#if SS_SIMULATION
static inline _Noreturn void Job_ExceedBudget(void)
{
    for (;;)
    {
        __asm__ volatile("nop");
    }
}
#else
static inline void Job_RunPeriodic(void)
{
    /* The development build completes bounded work each period. */
    for (;;)
    {
        SsBudget budget;
        if (ss_kernel_thread_budget(&budget) != SS_OK ||
            ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
#endif
#endif
