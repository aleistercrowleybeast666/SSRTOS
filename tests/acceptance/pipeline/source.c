#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

void Source_Run(void)
{
    uint32_t sample = 0u;
    for (;;)
    {
        SsDelivery delivery;
        sample = (sample + 307u) & 4095u;
        if (ss_app_port_write(SS_PORT_SAMPLE, sample, &delivery) != SS_OK ||
            delivery.delivered != 1u || delivery.failed != 0u)
        {
            return;
        }
        if (ss_kernel_job_complete() != SS_OK) { return; }
    }
}
