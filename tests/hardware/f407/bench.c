/* Reference wiring only. Do not program without confirming PA2/PA3 and HSI. */
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_driver.h"
#include "ss_config.h"

static volatile SsResult bench_status;

void Bench_Run(void)
{
    const uint8_t greeting[] = "SSRTOS F407 HSI DMA\r\n";
    for (;;)
    {
        bench_status = ss_driver_uart_transmit_async(SS_DEVICE_USART2, greeting, sizeof greeting - 1, 100);
        if (bench_status == SS_OK)
        {
            bench_status = ss_comm_notify_wait(120);
            if (bench_status == SS_OK && (ss_comm_notify_take_try() & SS_DRIVER_DMA_DONE) != 0)
            {
                bench_status = ss_driver_uart_completion_try(SS_DEVICE_USART2);
            }
        }
        ss_kernel_time_sleep(1000);
    }
}
