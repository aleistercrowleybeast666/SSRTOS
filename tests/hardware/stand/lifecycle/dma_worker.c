/* USART2 TX DMA to the peripheral only. No pin name or AF is assigned.
 * A 64-byte transfer at 4800 baud lasts longer than one 80 ms frame.
 * DMA completion frees the staged span. It is not a wire-drain signal. */
#include "ss_app.h"
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "dma_evidence.h"

static volatile uint32_t s_data = 41u;
static volatile uint32_t s_bss;

static void Worker_Publish(uint32_t value)
{
    SsDelivery delivery;
    if (ss_app_port_write(SS_PORT_PULSE, value, &delivery) != SS_OK ||
        delivery.delivered != 1u || delivery.failed != 0u)
    {
        for (;;) { (void)ss_kernel_job_complete(); }
    }
}

static _Noreturn void Worker_Fail(uint32_t error)
{
    Worker_Publish(EVIDENCE_FAILED | error);
    for (;;) { (void)ss_kernel_job_complete(); }
}

static void Dma_CheckClean(void)
{
    if (ss_driver_uart_completion_try(SS_DEVICE_USART2) != SS_EMPTY ||
        ss_comm_notify_take_try() != 0u) { Worker_Fail(1u); }
}

static void Dma_Collect(SsResult status)
{
    const uint32_t notice = ss_comm_notify_take_try();
    const SsResult result = ss_driver_uart_completion_try(SS_DEVICE_USART2);
    if (notice != SS_DRIVER_DMA_DONE || result != status)
    {
        /* Keep both observations even if the notification was lost. */
        const uint32_t flags = (notice == SS_DRIVER_DMA_DONE) ? 1u : (notice == 0u ? 0u : 2u);
        Worker_Fail(UINT32_C(0x02000000) | (flags << 16u) |
                    ((0u - (uint32_t)status) << 8u) | (0u - (uint32_t)result));
    }
    Dma_CheckClean();
}

static void Dma_Start(uint32_t length, SsTick timeout, uint32_t check_busy)
{
    uint8_t bytes[64];
    for (uint32_t i = 0u; i < sizeof(bytes); ++i) { bytes[i] = (uint8_t)(i ^ s_bss); }
    if (ss_driver_uart_transmit_async(SS_DEVICE_USART2, bytes, length, timeout) != SS_OK)
    {
        Worker_Fail(3u);
    }
    if (check_busy != 0u &&
        (ss_driver_uart_completion_try(SS_DEVICE_USART2) != SS_BUSY ||
         ss_driver_uart_transmit_async(SS_DEVICE_USART2, bytes, 1u, 50u) != SS_BUSY))
    {
        Worker_Fail(4u);
    }
}

static void Dma_LeaveReceipt(void)
{
    Dma_Start(8u, 24u, 0u);
    /* Wait does not consume the bit or the driver's separate receipt. */
    if (ss_comm_notify_wait(16u) != SS_OK || ss_comm_notify_wait(0u) != SS_OK)
    {
        Worker_Fail(5u);
    }
    uint8_t byte = 0u;
    if (ss_driver_uart_transmit_async(SS_DEVICE_USART2, &byte, 1u, 5u) != SS_BUSY)
    {
        Worker_Fail(6u);
    }
}

static void Dma_TestLifecycle(uint32_t round, uint32_t *evidence)
{
    switch (round)
    {
    case 1u: /* Paused during transmission. Receipt retained across resume. */
        Dma_Start(64u, 200u, 1u);
        *evidence |= EVIDENCE_BUSY;
        break;
    case 4u:
        Dma_Collect(SS_OK);
        *evidence |= EVIDENCE_OK;
        break;
    case 5u:
        Dma_Start(64u, 2u, 0u);
        break;
    case 6u: /* Timeout consumed exactly once. A new transfer is in flight at UDF. */
        Dma_Collect(SS_TIMEOUT);
        Dma_Start(64u, 200u, 1u);
        *evidence |= EVIDENCE_TIMEOUT | EVIDENCE_BUSY;
        break;
    case 7u:
        Dma_Start(8u, 24u, 0u);
        break;
    case 8u: /* Supervisor restarts this application with TX still active. */
        Dma_Collect(SS_OK);
        Dma_Start(64u, 200u, 1u);
        *evidence |= EVIDENCE_BUSY | EVIDENCE_OK;
        break;
    case 9u:
        break;
    case 10u: /* Supervisor stops an application with both channels unconsumed. */
        Dma_LeaveReceipt();
        *evidence |= EVIDENCE_HELD;
        break;
    default:
        Worker_Fail(7u);
    }
}

static void Dma_TestReuse(uint32_t local, uint32_t *evidence)
{
    if (local > 1u)
    {
        if ((local & 1u) == 0u)
        {
            Dma_Collect(SS_TIMEOUT);
            *evidence |= EVIDENCE_TIMEOUT;
        }
        else
        {
            Dma_Collect(SS_OK);
            *evidence |= EVIDENCE_OK;
        }
    }
    if ((local & 1u) != 0u) { Dma_Start(64u, 2u, 0u); }
    else { Dma_Start(8u, 24u, 0u); }
}

void Worker_Run(void)
{
    for (uint32_t local = 1u; ; ++local)
    {
        uint32_t evidence = 0u;
        if (++s_bss != local || ++s_data != 41u + local || ss_app_stop(1u) != SS_DENIED)
        {
            Worker_Fail(8u);
        }
        const uint32_t round = 1u + ss_kernel_time_now() / 40u;
        if (local == 1u)
        {
            Dma_CheckClean();
            evidence |= EVIDENCE_FRESH;
        }
        if (round <= 11u) { Dma_TestLifecycle(round, &evidence); }
        else { Dma_TestReuse(local, &evidence); }
        Worker_Publish(evidence | local);
        if (round == 6u) { __asm__ volatile("udf #0"); }
        if (ss_kernel_job_complete() != SS_OK) { Worker_Fail(9u); }
    }
}
