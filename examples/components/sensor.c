#include "ss_app.h"
#include "ss_kernel.h"
#include "ss_config.h"

#define SAMPLE_TICKS 10u

void Sensor_Run(void)
{
    uint32_t reading = 0;
    for (;;)
    {
        SsDelivery result;
        if (ss_app_port_write(SS_PORT_SAMPLE, ++reading, &result) != SS_OK)
        {
            ss_kernel_time_sleep(SAMPLE_TICKS);
        }
        ss_kernel_time_sleep(SAMPLE_TICKS);
    }
}
