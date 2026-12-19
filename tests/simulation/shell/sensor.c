#include "ss_config.h"
#include "ss_app.h"
#include "ss_kernel.h"
#include "ss_service.h"

SsResult Sensor_GetScale(uint32_t argument, uint32_t *value)
{
    (void)argument;
    SsSnapshot view;
    SsBudget budget;
    uint32_t control;
    __asm__ volatile("mrs %0, CONTROL" : "=r"(control));
    if ((control & 1u) == 0u ||
        ss_service_shell_query(SS_QUERY_TIME, 0, &view) != SS_DENIED ||
        ss_service_shell_control(0, SS_CONTROL_STOP) != SS_DENIED ||
        ss_service_log_level_set(4u) != SS_DENIED ||
        ss_kernel_thread_budget(&budget) != SS_OK || budget.frame_phase < 40u ||
        budget.frame_phase >= 80u || budget.thread_remaining > 30u)
    {
        return SS_FAULT;
    }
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
