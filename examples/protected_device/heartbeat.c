#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_driver.h"
#include "ss_test.h"

void Heartbeat_Run(void)
{
    uint32_t beats = 0u;
    for (;;)
    {
        SsDelivery report;
        uint32_t counter;
#if SS_SIMULATION
        if (ss_driver_device_check(SS_DEVICE_TIM2, SS_DRIVER_READ, 0u, 0u) != SS_OK ||
            ss_driver_device_check(SS_DEVICE_TIM2, SS_DRIVER_READ, 1u, 1u) != SS_DENIED ||
            ss_driver_device_check(SS_DEVICE_TIM2, SS_DRIVER_DMA, 0u, 0u) != SS_DENIED ||
            ss_driver_device_check(SS_DEVICE_TIM2, SS_DRIVER_WRITE, 0u, 0u) != SS_DENIED ||
            ss_driver_pwm_write(SS_DEVICE_TIM2, 1u, 0u) != SS_DENIED)
        {
            ss_arch_simulation_end(3u);
        }
#endif
        /* Validate the call. The simulated timer rate is not evidence
         * for the physical clock frequency or PWM waveform. */
        if (ss_driver_timer_read(SS_DEVICE_TIM2, &counter) != SS_OK ||
            ss_app_port_write(SS_PORT_LIVE, ++beats, &report) != SS_OK ||
            ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
