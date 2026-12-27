#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#if SS_SIMULATION
#include "ss_test.h"
#endif

/* Only the local input contract is visible here. No driver or producer ID. */
void Client_Run(void)
{
    volatile uint32_t latest = 0u;
#if SS_SIMULATION
    uint32_t expected = 1u;
#endif
    for (;;)
    {
        SsSample reading;
        const SsResult status = ss_app_port_read_try(SS_PORT_READING, &reading);
        if (status == SS_OK)
        {
            latest = reading.value;
        }
        (void)latest;
#if SS_SIMULATION
        /* Require two fresh deliveries. The counter rate is board dependent. */
        if (status != SS_OK || reading.generation != 1u || reading.sequence != expected)
        {
            ss_arch_simulation_end(1u);
        }
        if (expected == 2u)
        {
            ss_arch_simulation_end(0u);
        }
        ++expected;
#endif
        if (ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
