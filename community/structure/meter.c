#include "counter.h"
#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

/* Report the raw counter through a local port. No reference to a consumer. */
void Meter_Run(void)
{
    for (;;)
    {
        uint32_t value;
        SsDelivery delivery;
        if (Counter_TryRead(SS_DEVICE_TIM2, &value) != COUNTER_READ_OK ||
            ss_app_port_write(SS_PORT_SAMPLE, value, &delivery) != SS_OK ||
            delivery.failed != 0u)
        {
            return;
        }
        if (ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
