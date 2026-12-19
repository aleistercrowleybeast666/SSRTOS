#ifndef __STATUS_H
#define __STATUS_H
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_test.h"

static _Noreturn void Sample_Finish(uint32_t status)
{
#if SS_SIMULATION
    ss_arch_simulation_end(status);
#else
    /* Retain the first error in ordinary builds for SWD inspection. */
    static volatile uint32_t firstError;
    if (firstError == 0u)
    {
        firstError = status;
    }
    for (;;)
    {
        (void)ss_kernel_time_sleep(firstError == 0u ? 1000u : 250u);
    }
#endif
}
#endif
