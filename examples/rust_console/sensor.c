#include "ss_config.h"
#include "ss_app.h"
#include "ss_kernel.h"
#include "ss_service.h"

SsResult Sensor_GetScale(uint32_t argument, uint32_t *value)
{
    (void)argument;
    return ss_service_parameter_get(SS_PARAM_SCALE, value);
}

SsResult Sensor_SetScale(uint32_t argument, uint32_t *value)
{
    SsResult status = ss_service_parameter_set(SS_PARAM_SCALE, argument);
    if (status == SS_OK)
    {
        *value = argument;
        (void)ss_service_work_signal(1u);
    }
    return status;
}

void Sensor_Run(void)
{
    uint32_t sample = 0;
    if (ss_service_work_submit(1u, 0u, 25u, 0u) != SS_OK ||
        ss_service_work_submit(2u, 0u, 0u, 1u) != SS_OK)
    {
        return;
    }
    for (;;)
    {
        SsWork work;
        (void)ss_service_sensor_dispatch_try();
        if (ss_service_work_take_try(&work) == SS_OK)
        {
            uint32_t scale;
            SsDelivery report;
            if (ss_service_parameter_get(SS_PARAM_SCALE, &scale) == SS_OK)
            {
                sample += work.releases;
                (void)ss_app_port_write(SS_PORT_SAMPLE, sample * scale, &report);
                (void)ss_service_log_write(2u, work.key, sample * scale);
            }
        }
        (void)ss_service_watchdog_feed();
        (void)ss_kernel_time_sleep(2u);
    }
}
