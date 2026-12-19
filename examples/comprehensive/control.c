#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

static uint32_t output;

SsResult Control_GetTarget(uint32_t argument, uint32_t *value)
{
    (void)argument;
    return ss_service_parameter_get(SS_PARAM_TARGET, value);
}

SsResult Control_SetTarget(uint32_t argument, uint32_t *value)
{
    SsResult result = ss_service_parameter_set(SS_PARAM_TARGET, argument);
    if (result == SS_OK)
    {
        *value = argument;
    }
    return result;
}

SsResult Control_GetOutput(uint32_t argument, uint32_t *value)
{
    (void)argument;
    *value = output;
    return SS_OK;
}

static uint32_t Control_ComputeDemand(void)
{
    uint32_t target;
    SsSample feedback;
    if (ss_service_parameter_get(SS_PARAM_TARGET, &target) != SS_OK ||
        ss_app_port_read_try(SS_PORT_FEEDBACK, &feedback) != SS_OK ||
        feedback.value < 400u || feedback.value > 900u || target <= feedback.value)
    {
        return 0u;
    }
    uint32_t demand = 4u * (target - feedback.value);
    return demand > 1000u ? 1000u : demand;
}

void Control_Run(void)
{
    /* This example writes only to SSRTOS ports. No physical actuator. */
    for (;;)
    {
        (void)ss_service_control_dispatch_try();
        uint32_t previous = output;
        output = Control_ComputeDemand();
        if ((previous == 0u) != (output == 0u))
        {
            (void)ss_service_log_write(1u, 21u, output);
        }
        SsDelivery report = {0};
        SsResult result = ss_app_port_write(SS_PORT_COMMAND, output, &report);
        if (result != SS_OK && (result != SS_PARTIAL || (report.failed & (1u << 4)) != 0u))
        {
            (void)ss_service_log_write(1u, 22u, report.failed);
        }
        (void)ss_service_watchdog_feed();
        (void)ss_kernel_time_sleep(5u);
    }
}
