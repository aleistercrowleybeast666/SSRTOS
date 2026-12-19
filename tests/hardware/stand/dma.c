/* Internal UART register transfers only. The test platform has no muxed pads.
 * SWD observes the previous completed cycle through the dedicated 64-byte
 * DMA staging allocation. This also covers H743 D-cache cleaning. */
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

static volatile uint32_t s_dma_failure;

static _Noreturn void Dma_Fail(uint32_t reason)
{
    s_dma_failure = reason;
    for (;;) { (void)ss_kernel_time_sleep(100u); }
}

static void Dma_Send(uint32_t *packet, SsTick timeout, SsResult expected)
{
    const SsId uart = SS_DEVICE_USART2;
    if (ss_driver_uart_transmit_async(uart, (const uint8_t *)packet, 64u, timeout) != SS_OK)
    {
        Dma_Fail(10u + timeout);
    }
    /* The caller is free to change its own bytes after the kernel copy. */
    packet[0] = 0u;
    if (ss_driver_uart_transmit_async(uart, (const uint8_t *)packet, 64u, 20u) != SS_BUSY)
    {
        Dma_Fail(40u);
    }
    if (ss_comm_notify_wait(50u) != SS_OK || ss_comm_notify_take_try() != SS_DRIVER_DMA_DONE)
    {
        Dma_Fail(41u);
    }
    if (ss_driver_uart_completion_try(uart) != expected ||
        ss_driver_uart_completion_try(uart) != SS_EMPTY)
    {
        Dma_Fail(42u + timeout);
    }
}

void Dma_Run(void)
{
    uint32_t packet[16] = {0};
    uint32_t rounds = 0u;
    if (ss_driver_uart_transmit_async(SS_DEVICE_USART2, (const uint8_t *)packet, 64u, 0u) != SS_INVALID)
    {
        Dma_Fail(1u);
    }
    for (;;)
    {
        packet[0] = UINT32_C(0x53534431);
        packet[1] = 1u;
        packet[2] = 0u;
        packet[3] = rounds;
        packet[4] = ss_kernel_time_now();
        packet[5] = rounds;
        packet[6] = 0x3fu;
        packet[7] = rounds;
        for (uint32_t i = 8u; i < 16u; ++i)
        {
            packet[i] = UINT32_C(0x55aaf000) ^ rounds ^ (i << 8u);
        }
        /* At 115200 baud a 64-byte frame takes over five milliseconds.
         * Test timeout, consumption, clean reuse, IRQ completion and rearm. */
        Dma_Send(packet, 1u, SS_TIMEOUT);
        packet[0] = UINT32_C(0x53534431);
        Dma_Send(packet, 20u, SS_OK);
        ++rounds;
        if (ss_kernel_time_sleep(4u) != SS_OK) { Dma_Fail(70u); }
    }
}
