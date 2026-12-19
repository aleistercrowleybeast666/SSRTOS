#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

void Heartbeat_Run(void)
{
    uint32_t beats = 0u;
    for (;;)
    {
        SsDelivery report;
        if (ss_app_port_write(SS_PORT_LIVE, ++beats, &report) != SS_OK ||
            ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
