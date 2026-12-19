#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "frame.h"

static uint32_t frames;

SsResult Telemetry_GetCount(uint32_t argument, uint32_t *value)
{
    (void)argument;
    *value = frames;
    return SS_OK;
}

void Telemetry_Run(void)
{
    for (;;)
    {
        SsSample sample;
        (void)ss_service_telemetry_dispatch_try();
        if (ss_app_port_wait(SS_PORT_COMMAND, 10u) == SS_OK &&
            ss_app_port_read_try(SS_PORT_COMMAND, &sample) == SS_OK && sample.value <= 1000u)
        {
            SsDelivery report;
            uint32_t frame = Frame_Encode(sample.sequence, sample.value);
            if (ss_app_port_write(SS_PORT_FRAME, frame, &report) == SS_OK)
            {
                ++frames;
            }
        }
    }
}
