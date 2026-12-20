#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_test.h"

/* Inspect this private application object with a debugger on the target. */
static volatile struct
{
    uint32_t samples;
    uint32_t last_average;
    uint32_t failure;
} s_pipeline;

static void Pipeline_ReportFailure(uint32_t reason)
{
    s_pipeline.failure = reason;
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#endif
}

void Observer_Run(void)
{
    /* The fourteenth synthetic sample wraps from 3991 to 202. */
    static const uint32_t expected[] = {
        153u, 383u, 652u, 940u, 1237u, 1539u, 1844u, 2150u,
        2456u, 2763u, 3070u, 3377u, 3684u, 1943u, 1226u, 1021u
    };
    uint32_t index = 0u;
    for (;;)
    {
        SsSample average;
        if (ss_app_port_read_try(SS_PORT_AVERAGE, &average) != SS_OK)
        {
            Pipeline_ReportFailure(1u);
            return;
        }
        if (average.value > 4095u || average.generation != 1u)
        {
            Pipeline_ReportFailure(2u);
            return;
        }
        if (index < sizeof(expected) / sizeof(expected[0]))
        {
            if (average.sequence != index + 1u || average.value != expected[index])
            {
                Pipeline_ReportFailure(3u);
                return;
            }
            ++index;
        }
        s_pipeline.last_average = average.value;
        ++s_pipeline.samples;
#if SS_SIMULATION
        if (index == sizeof(expected) / sizeof(expected[0])) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_job_complete() != SS_OK)
        {
            Pipeline_ReportFailure(4u);
            return;
        }
    }
}
