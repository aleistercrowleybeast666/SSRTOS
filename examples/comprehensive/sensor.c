/* Simulated thermal input, 48.0 to 52.0 degrees in tenths. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

static uint32_t latest;

SsResult Sensor_GetReading(uint32_t argument, uint32_t *value)
{
    (void)argument;
    *value = latest;
    return SS_OK;
}

void Sensor_Run(void)
{
    uint32_t phase = 0u;
    if (ss_service_work_submit(1u, 0u, 10u, 0u) != SS_OK)
    {
        return;
    }
    for (;;)
    {
        SsWork work;
        (void)ss_service_sensor_dispatch_try();
        if (ss_service_work_take_try(&work) == SS_OK)
        {
            phase = (phase + work.releases % 80u) % 80u;
            latest = 480u + (phase > 40u ? 80u - phase : phase);
            SsDelivery report = {0};
            SsResult result = ss_app_port_write(SS_PORT_READING, latest, &report);
            if (result != SS_OK && (result != SS_PARTIAL || (report.failed & 1u) != 0u))
            {
                /* Route 0 is the control path. Do not retry healthy subscribers. */
                (void)ss_service_log_write(1u, 11u, report.failed);
            }
        }
        (void)ss_service_watchdog_feed();
        (void)ss_kernel_time_sleep(2u);
    }
}
