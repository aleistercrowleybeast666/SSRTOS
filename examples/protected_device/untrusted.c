#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_driver.h"
#include "ss_test.h"

void Client_Run(void)
{
#if SS_SIMULATION
    /* A public device number is not a capability. The rejected read
     * leaves the caller's output unchanged. No driver output is wired. */
    uint32_t sample = 0xa55au;
    if (ss_driver_device_check(0u, SS_DRIVER_READ, 0u, 0u) != SS_DENIED ||
        ss_driver_timer_read(0u, &sample) != SS_DENIED || sample != 0xa55au ||
        ss_driver_pwm_write(0u, 1u, 0u) != SS_DENIED)
    {
        ss_arch_simulation_end(1u);
    }
    /* A direct attempt to read TIM2_CNT must fault even though a
     * different application's timer driver is active. */
    (void)*(volatile const uint32_t *)0x40000024u;
    ss_arch_simulation_end(2u);
#else
    for (;;)
    {
        if (ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
#endif
}
