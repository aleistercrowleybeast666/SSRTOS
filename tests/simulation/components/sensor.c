#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_config.h"
#include "ss_probe.h"

static volatile uint32_t data_value = 10;
static volatile uint32_t bss_value;

void Sensor_Run(void)
{
    SsDelivery status;
    if (bss_value != 0 || data_value != 10)
    {
        Probe_Finish(20, "private memory not reset");
    }
    bss_value = 1;
    if (ss_app_port_write(SS_PORT_SAMPLE, ++data_value, &status) != SS_OK ||
        status.delivered != 3u || status.failed != 0)
    {
        Probe_Finish(21, "first delivery");
    }
    if (ss_app_port_write(SS_PORT_SAMPLE, ++data_value, &status) != SS_PARTIAL ||
        status.delivered != 1u || status.failed != 2u || status.first_error != SS_FULL)
    {
        Probe_Finish(22, "fanout");
    }
    for (;;)
    {
        ss_kernel_time_sleep(1000);
    }
}
