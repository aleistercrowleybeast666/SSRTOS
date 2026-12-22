/* No UART pads. A full payload lasts about 133 ms at 4800 baud.
 * The supervisor runs after 40 ms and the next worker turn after 160 ms. */
#include "cache_trial.h"
#include "ss_comm.h"

static volatile uint32_t s_local;
static volatile uint32_t s_error;

static _Noreturn void Worker_Fail(uint32_t code)
{
    s_error = code;
    for (;;) { (void)ss_kernel_job_complete(); }
}

static void Dma_CheckEmpty(void)
{
    if (ss_driver_uart_completion_try(SS_DEVICE_USART2) != SS_EMPTY ||
        ss_comm_notify_take_try() != 0u) { Worker_Fail(1u); }
}

static void Dma_Collect(SsResult expected)
{
    if (ss_comm_notify_take_try() != SS_DRIVER_DMA_DONE ||
        ss_driver_uart_completion_try(SS_DEVICE_USART2) != expected) { Worker_Fail(2u); }
    Dma_CheckEmpty();
}

static void Dma_Submit(TrialPacket *packet, uint32_t length, SsTick timeout)
{
    const uint8_t *data = (const uint8_t *)packet;
    if (ss_driver_uart_transmit_async(SS_DEVICE_USART2, data, length, timeout) != SS_OK)
    {
        Worker_Fail(3u);
    }
    /* The kernel must own a copy before returning. Change both halves. */
    packet->magic = 0u;
    packet->last_commit = 0u;
    if (ss_driver_uart_completion_try(SS_DEVICE_USART2) != SS_BUSY ||
        ss_driver_uart_transmit_async(SS_DEVICE_USART2, data, 1u, 50u) != SS_BUSY)
    {
        Worker_Fail(4u);
    }
}

static uint32_t Dma_Exercise(uint32_t round, TrialPacket *packet)
{
    packet->magic = Trial_Seed | round;
    packet->last_commit = ~round;
    switch (round)
    {
    case 1u:
    case 5u:
        Dma_Submit(packet, sizeof(*packet), 160u);
        return Trial_Fresh | Trial_Busy;
    case 3u:
        Dma_Collect(SS_OK);
        Dma_Submit(packet, sizeof(*packet), 2u);
        return Trial_Success | Trial_Busy;
    case 4u:
        Dma_Collect(SS_TIMEOUT);
        Dma_Submit(packet, sizeof(*packet), 160u);
        __asm__ volatile("udf #0" ::: "memory");
        Worker_Fail(5u);
    case 6u:
        Dma_Submit(packet, 8u, 48u);
        if (ss_comm_notify_wait(16u) != SS_OK || ss_comm_notify_wait(0u) != SS_OK ||
            ss_driver_uart_transmit_async(SS_DEVICE_USART2, (uint8_t *)packet, 1u, 5u) != SS_BUSY)
        {
            Worker_Fail(6u);
        }
        return Trial_Fresh | Trial_Held;
    default:
        Worker_Fail(7u);
    }
}

static uint32_t Dma_Reuse(uint32_t round, TrialPacket *packet)
{
    SsRecordInfo info;
    uint32_t evidence = Trial_Fresh;
    if (s_local != round - 7u ||
        ss_app_port_read_bytes_try(SS_PORT_PROOF, packet, sizeof(*packet), &info) != SS_OK ||
        info.generation != 1u || info.schema_version != 1u ||
        packet->magic != Trial_Magic || packet->round != round - 1u ||
        packet->first_commit != packet->round || packet->last_commit != packet->round)
    {
        Worker_Fail(8u);
    }
    if (s_local > 1u)
    {
        const uint32_t expired = (s_local & 1u) == 0u;
        Dma_Collect(expired ? SS_TIMEOUT : SS_OK);
        evidence = expired ? Trial_Timeout : Trial_Success;
    }
    Dma_Submit(packet, sizeof(*packet), (s_local & 1u) != 0u ? 2u : 160u);
    return evidence | Trial_Busy;
}

void Worker_Run(void)
{
    for (;;)
    {
        SsDelivery report;
        TrialPacket packet = {0};
        const uint32_t round = Trial_Round();
        ++s_local;
        if (s_local == 1u) { Dma_CheckEmpty(); }
        const uint32_t result = round < 8u ? Dma_Exercise(round, &packet) : Dma_Reuse(round, &packet);
        if (ss_app_port_write(SS_PORT_PULSE, result, &report) != SS_OK ||
            report.delivered != 1u || report.failed != 0u ||
            ss_kernel_job_complete() != SS_OK) { Worker_Fail(9u); }
    }
}
