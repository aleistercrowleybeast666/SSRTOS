#include "ss_driver.h"
#include "ss_protection.h"
#include "stand_plan.h"

void Client_Run(void)
{
    uint32_t sample = 0xa55au;
    if (ss_driver_device_check(0u, SS_DRIVER_READ, 0u, 0u) != SS_DENIED ||
        ss_driver_timer_read(0u, &sample) != SS_DENIED || sample != 0xa55au ||
        ss_driver_pwm_write(0u, 1u, 0u) != SS_DENIED)
    {
        return;
    }
    /* A separate read-only negative check. No alternate functions assigned. */
    (void)*(volatile const uint32_t *)STAND_TIMER_COUNTER;
}
