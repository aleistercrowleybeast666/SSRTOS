#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

static uint32_t count;

SsResult Recorder_GetCount(uint32_t argument, uint32_t *value)
{
    (void)argument;
    *value = count;
    return SS_OK;
}

void Recorder_Run(void)
{
    for (;;)
    {
        SsSample sample;
        (void)ss_service_recorder_dispatch_try();
        if (ss_app_port_read_try(SS_PORT_RAW, &sample) == SS_OK)
        {
            (void)ss_service_log_write(1u, 31u, sample.value);
            ++count;
        }
        if (ss_app_port_read_try(SS_PORT_APPLIED, &sample) == SS_OK)
        {
            (void)ss_service_log_write(1u, 32u, sample.value);
            ++count;
        }
#if SS_SIMULATION
        /* Emulate an independent recorder failure after recording both
         * raw and applied data. No injection path in ordinary firmware. */
        if (count >= 16u)
        {
            __asm__ volatile("udf #0");
        }
#endif
        (void)ss_kernel_time_sleep(3u);
    }
}
