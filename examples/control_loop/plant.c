/* A one-pole plant in software. No ADC, PWM or other hardware I/O. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_test.h"

static volatile uint32_t s_plant_failure;

static _Noreturn void Plant_Fail(uint32_t reason)
{
    s_plant_failure = reason;
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#else
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}

void Plant_Run(void)
{
    uint32_t value = 0u;
    uint32_t command = 0u;
    uint32_t previous = 0u;
    uint32_t first = 1u;
    for (;;)
    {
        if (first == 0u)
        {
            SsSample state;
            SsResult result = ss_app_port_read_try(SS_PORT_PREVIOUS, &state);
            if (result != SS_OK) { Plant_Fail(100u + (uint32_t)result); }
            if (state.sequence != previous) { Plant_Fail(11u); }
            if (state.generation != 1u || state.value > 4095u) { Plant_Fail(14u); }
            if (state.tick_low != 2u * previous - 1u) { Plant_Fail(15u); }
            command = state.value;
        }
        first = 0u;
        value = (7u * value + command + 4u) / 8u;
        SsDelivery report;
        if (ss_app_port_write(SS_PORT_SAMPLE, value, &report) != SS_OK ||
            report.failed != 0u || report.delivered != 1u)
        {
            Plant_Fail(12u);
        }
        ++previous;
        if (ss_kernel_job_complete() != SS_OK) { Plant_Fail(13u); }
    }
}
