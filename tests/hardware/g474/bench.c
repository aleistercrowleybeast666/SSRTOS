/* Confirm probe, MCU, clock and routing before use. The reference FDCAN
 * controller runs in internal loopback. No CAN transceiver is required. */
#include "ss_kernel.h"
#include "ss_driver.h"
#include "ss_config.h"
#include "ss_comm.h"

#define BENCH_FRAME_ID 0x123u
#define BENCH_LIMIT_TICKS 100u
static volatile SsResult bench_status;
static volatile uint32_t completed;
static volatile uint32_t adc_sample;
static volatile uint32_t timer_sample;

static SsResult Bench_CheckLoopback(void)
{
    uint8_t data[64];
    SsCanFdPayload reply;
    for (unsigned i = 0; i < sizeof data; ++i)
    {
        data[i] = (uint8_t)(i + completed);
    }
    if (ss_driver_fdcan_send_try(SS_DEVICE_FDCAN1, BENCH_FRAME_ID + 1u, data, sizeof data) != SS_DENIED)
    {
        return SS_FAULT;
    }
    SsResult result = ss_driver_fdcan_send_try(SS_DEVICE_FDCAN1, BENCH_FRAME_ID, data, sizeof data);
    if (result != SS_OK)
    {
        return result;
    }
    for (unsigned n = 0; n < BENCH_LIMIT_TICKS; ++n)
    {
        result = ss_driver_fdcan_receive_try(SS_DEVICE_FDCAN1, BENCH_FRAME_ID, &reply);
        if (result == SS_WOULD_BLOCK)
        {
            if (ss_kernel_time_sleep(1) != SS_OK)
            {
                return SS_STATE;
            }
            continue;
        }
        if (result != SS_OK || reply.length != sizeof data)
        {
            return SS_IO;
        }
        for (unsigned i = 0; i < reply.length; ++i)
        {
            if (reply.data[i] != data[i])
            {
                return SS_IO;
            }
        }
        return SS_OK;
    }
    return SS_TIMEOUT;
}

static SsResult Bench_SendStatus(void)
{
    const uint8_t text[] = "SSRTOS G474 FDCAN64 DMA\r\n";
    SsResult result = ss_driver_uart_transmit_async(SS_DEVICE_USART2, text, sizeof text - 1, BENCH_LIMIT_TICKS);
    if (result != SS_OK)
    {
        return result;
    }
    if (ss_comm_notify_wait(BENCH_LIMIT_TICKS + 20u) != SS_OK ||
        (ss_comm_notify_take_try() & SS_DRIVER_DMA_DONE) == 0)
    {
        return SS_TIMEOUT;
    }
    return ss_driver_uart_completion_try(SS_DEVICE_USART2);
}

void Bench_Run(void)
{
    for (;;)
    {
        uint32_t value;
        bench_status = ss_driver_timer_read(SS_DEVICE_TIM1, &value);
        if (bench_status != SS_OK)
        {
            return;
        }
        timer_sample = value;
        bench_status = ss_driver_adc_read(SS_DEVICE_ADC1, 1u, &value);
        if (bench_status != SS_OK)
        {
            return;
        }
        adc_sample = value;
        bench_status = Bench_CheckLoopback();
        if (bench_status != SS_OK)
        {
            return;
        }
        bench_status = Bench_SendStatus();
        if (bench_status != SS_OK)
        {
            return;
        }
        ++completed;
        if (ss_kernel_time_sleep(1000u) != SS_OK)
        {
            return;
        }
    }
}
