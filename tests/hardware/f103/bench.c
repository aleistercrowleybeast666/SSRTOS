/* Reference wiring only. Check USART2 PA2/PA3 and reset clock before use. */
#include "ss_kernel.h"
#include "ss_driver.h"
#include "ss_config.h"

static volatile uint32_t heartbeat;
static volatile uint32_t counter;

void Bench_Run(void)
{
    const uint8_t line[] = "SSRTOS F103 HSI\r\n";
    for (;;)
    {
        uint32_t count;
        if (ss_driver_timer_read(SS_DEVICE_TIM2, &count) != SS_OK)
        {
            return;
        }
        counter = count;
        for (unsigned i = 0; i < sizeof line - 1u; ++i)
        {
            SsResult result = ss_driver_uart_send_try(SS_DEVICE_USART2, line[i]);
            for (unsigned trial = 0; trial < 4 && result == SS_WOULD_BLOCK; ++trial)
            {
                if (ss_kernel_time_sleep(1) != SS_OK)
                {
                    return;
                }
                result = ss_driver_uart_send_try(SS_DEVICE_USART2, line[i]);
            }
            if (result != SS_OK)
            {
                return;
            }
        }
        ++heartbeat;
        if (ss_kernel_time_sleep(1000) != SS_OK)
        {
            return;
        }
    }
}
