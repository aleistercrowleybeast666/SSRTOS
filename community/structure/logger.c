#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

#define LOGGER_POLL_TICKS 5u

/* A local observation point only. This example has no storage or serial output. */
void Logger_Run(void)
{
    volatile uint32_t latest = 0u;
    for (;;)
    {
        SsSample reading;
        if (ss_app_port_read_try(SS_PORT_READING, &reading) == SS_OK)
        {
            latest = reading.value;
        }
        (void)latest;
        if (ss_kernel_time_sleep(LOGGER_POLL_TICKS) != SS_OK)
        {
            return;
        }
    }
}
