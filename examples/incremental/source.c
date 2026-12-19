#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "tuning.h"

void Source_Run(void)
{
    uint32_t value = 0;
    for (;;)
    {
        SsDelivery delivery;
        value = (value + SOURCE_STEP) & 4095u;
        (void)ss_app_port_write(SS_PORT_SAMPLE, value, &delivery);
        (void)ss_kernel_job_complete();
    }
}
