/* This worker owns both the parameter and the command handlers. It emulates a
 * local sensor without accessing external peripherals or enabling outputs. */
#include "ss_config.h"
#include "ss_app.h"
#include "ss_kernel.h"
#include "ss_service.h"

static uint32_t s_stalled;

SsResult Sensor_GetScale(uint32_t argument, uint32_t *value)
{
    (void)argument;
    return ss_service_parameter_get(SS_PARAM_SCALE, value);
}

SsResult Sensor_SetScale(uint32_t argument, uint32_t *value)
{
    const SsResult status = ss_service_parameter_set(SS_PARAM_SCALE, argument);
    if (status != SS_OK)
    {
        return status;
    }
    *value = argument;
    return ss_service_work_signal(1u);
}

SsResult Sensor_StopFeeding(uint32_t argument, uint32_t *value)
{
    (void)argument;
    s_stalled = 1u;
    *value = s_stalled;
    return SS_OK;
}

SsResult Sensor_TryFeed(uint32_t argument, uint32_t *value)
{
    (void)argument;
    *value = 0u;
    return ss_service_watchdog_feed();
}

static SsResult Sensor_CheckScope(void)
{
    SsSnapshot view;
    SsRecord record;
    if (ss_service_shell_query(SS_QUERY_WORK, 0u, &view) != SS_DENIED ||
        ss_service_log_read(0u, 0u, &record) != SS_DENIED ||
        ss_service_log_level_set(0u) != SS_DENIED ||
        ss_service_trace_enable(1u) != SS_DENIED)
    {
        return SS_FAULT;
    }
    return SS_OK;
}

void Sensor_Run(void)
{
    uint32_t sample = 0u;
    if (Sensor_CheckScope() != SS_OK || s_stalled != 0u ||
        ss_service_work_submit(1u, 0u, 5u, 0u) != SS_OK ||
        ss_service_work_submit(2u, 0u, 0u, 1u) != SS_OK)
    {
        return;
    }
    for (;;)
    {
        const SsResult command = ss_service_sensor_dispatch_try();
        if (command != SS_OK && command != SS_EMPTY && command != SS_STALE)
        {
            return;
        }
        SsWork work;
        const SsResult result = ss_service_work_take_try(&work);
        if (result == SS_OK)
        {
            uint32_t scale;
            SsDelivery report;
            if (ss_service_parameter_get(SS_PARAM_SCALE, &scale) != SS_OK)
            {
                return;
            }
            sample += work.releases;
            if (ss_app_port_write(SS_PORT_SAMPLE, (sample << 8) | scale, &report) != SS_OK ||
                report.delivered != 1u || report.failed != 0u)
            {
                return;
            }
            if (work.key == 2u && (work.events != 1u || ss_service_log_write(2u, 2u, scale) != SS_OK))
            {
                return;
            }
        }
        else if (result != SS_EMPTY)
        {
            return;
        }
        if ((!s_stalled && ss_service_watchdog_feed() != SS_OK) || ss_kernel_time_sleep(2u) != SS_OK)
        {
            return;
        }
    }
}
