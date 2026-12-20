#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_test.h"

/* This application has a distinct MPU region, port and time window.
 * A skipped release cannot be concealed by sampling the global clock. */
void Beacon_Run(void)
{
    for (uint32_t n = 1u; ; ++n)
    {
        SsDelivery sent;
        if (ss_app_port_write(SS_PORT_PULSE, n, &sent) != SS_OK ||
            sent.delivered != 4u || sent.failed != 0u ||
            ss_kernel_job_complete() != SS_OK)
        {
#if SS_SIMULATION
            ss_arch_simulation_end(71u);
#else
            return;
#endif
        }
    }
}
