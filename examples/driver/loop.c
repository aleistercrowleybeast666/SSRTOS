/* Standard, MPU. Requires an isolated MOSI-to-MISO jumper on SPI1. */
#include "echo.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_drivers.h"

#define LOOP_PERIOD_TICKS 20u
#define LOOP_RETRY_TICKS 500u

void Loop_Run(void)
{
    if (ss_driver_package_init() != SS_OK) { return; }
    uint8_t sequence = 0u;
    volatile uint32_t accepted = 0u;
    volatile uint32_t rejected = 0u;
    for (;;)
    {
        const SsResult reply = Echo_Exchange(SS_DEVICE_SPI1, sequence);
        if (reply == SS_OK)
        {
            ++accepted;
            ++sequence;
        }
        else
        {
            ++rejected;
        }
        const SsTick wait = (reply == SS_OK) ? LOOP_PERIOD_TICKS : LOOP_RETRY_TICKS;
        if (ss_kernel_time_sleep(wait) != SS_OK) { return; }
    }
}
