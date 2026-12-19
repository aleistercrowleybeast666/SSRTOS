#include "ss_kernel.h"
#include "ss_config.h"
#include "ss_driver.h"

#define LED_PIN 12u
#define LED_HALF_PERIOD_TICKS 500u

void Led_Run(void)
{
    uint32_t level = 0;
    while (ss_driver_gpio_write(SS_DEVICE_GPIOD, LED_PIN, level) == SS_OK)
    {
        level ^= 1u;
        ss_kernel_time_sleep(LED_HALF_PERIOD_TICKS);
    }
}
