/* No pin is assigned. The only external observation is the peer's SWD report. */
#include "ss_app.h"
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

#define WORKER_FAILURE_BIT UINT32_C(0x80000000)
#define UART_TIMEOUT_TICKS 12u

static void Worker_Publish(uint32_t value)
{
    SsDelivery delivery;
    if (ss_app_port_write(SS_PORT_PULSE, value, &delivery) != SS_OK ||
        delivery.delivered != 1u || delivery.failed != 0u)
    {
        /* The supervisor also detects a missing or incomplete group. */
        for (;;) { (void)ss_kernel_job_complete(); }
    }
}

static _Noreturn void Worker_Fail(uint32_t reason)
{
    Worker_Publish(WORKER_FAILURE_BIT | reason);
    for (;;) { (void)ss_kernel_job_complete(); }
}

static void Uart_StartRound(uint32_t round)
{
    uint8_t data[64];
    const SsId id = SS_DEVICE_USART2;
    if (round != 1u && (ss_comm_notify_take_try() != SS_DRIVER_DMA_DONE ||
                        ss_driver_uart_completion_try(id) != SS_OK))
    {
        Worker_Fail(11u);
    }
    if (ss_driver_uart_completion_try(id) != SS_EMPTY || ss_comm_notify_take_try() != 0u)
    {
        Worker_Fail(12u);
    }
    for (uint32_t i = 0u; i < sizeof(data); ++i)
    {
        data[i] = (uint8_t)(round + i);
    }
    if (ss_driver_uart_transmit_async(id, data, sizeof(data), UART_TIMEOUT_TICKS) != SS_OK)
    {
        Worker_Fail(13u);
    }
    /* Receive must stay independent of the outbound DMA lease. */
    SsDriverPacket packet = { .length = UINT32_MAX };
    const SsResult received = ss_driver_uart_read_try(id, &packet);
    if (received != SS_WOULD_BLOCK || packet.length != UINT32_MAX)
    {
        /* Failure 8E rr bb ll gives -SsResult, first byte and length.
         * FF means the sentinel survived. FE marks an invalid length. */
        const uint32_t length = packet.length == UINT32_MAX ? 0xffu :
                                (packet.length <= sizeof(packet.data) ? packet.length : 0xfeu);
        const uint32_t first = (received == SS_OK && length > 0u) ? packet.data[0] : 0u;
        Worker_Fail((14u << 24) | (((uint32_t)(-received) & 0xffu) << 16) |
                    (first << 8) | length);
    }
    uint32_t byte = UINT32_MAX;
    const SsResult single = ss_driver_uart_receive_try(id, &byte);
    if (single != SS_WOULD_BLOCK || byte != UINT32_MAX)
    {
        /* Failure 8F rr bb ll uses the same layout for the byte API. */
        const uint32_t length = byte == UINT32_MAX ? 0xffu : (byte <= 255u ? 1u : 0xfeu);
        const uint32_t first = (single == SS_OK) ? (byte & 0xffu) : 0u;
        Worker_Fail((15u << 24) | (((uint32_t)(-single) & 0xffu) << 16) |
                    (first << 8) | length);
    }
    if (ss_driver_uart_transmit_async(id, data, sizeof(data), UART_TIMEOUT_TICKS) != SS_BUSY)
    {
        Worker_Fail(16u);
    }
}

#ifdef SS_DEVICE_SPI1
static void Spi_Exchange(SsBusRequest *request)
{
    SsDriverPacket reply = { .length = UINT32_MAX };
    const SsId id = SS_DEVICE_SPI1;
    if (ss_driver_spi_start(id, 0u, request, 12u) != SS_OK) { Worker_Fail(22u); }
    for (uint32_t attempt = 0u; attempt < 32u; ++attempt)
    {
        const SsResult result = ss_driver_bus_poll_try(id, request->generation, &reply);
        if (result == SS_OK)
        {
            /* SPI1 shifts four frames with no pads. MISO values are unspecified. */
            if (reply.length != request->rx_length) { Worker_Fail(23u); }
            return;
        }
        if (result != SS_WOULD_BLOCK || reply.length != UINT32_MAX) { Worker_Fail(24u); }
    }
    Worker_Fail(25u);
}

static void Spi_StartRound(uint32_t *generation)
{
    const SsId id = SS_DEVICE_SPI1;
    SsDriverPacket reply = { .length = UINT32_MAX };
    SsBusRequest request = {
        .tx_length = 4u,
        .rx_length = 4u,
        .data = { 0x55u, 0xaau, 0x00u, 0xffu }
    };
    if (*generation != 0u &&
        (ss_driver_bus_poll_try(id, *generation, &reply) != SS_TIMEOUT ||
         reply.length != UINT32_MAX || ss_driver_bus_cancel(id, *generation) != SS_STALE))
    {
        Worker_Fail(21u);
    }
    Spi_Exchange(&request);
    if (ss_driver_spi_start(id, 0u, &request, 12u) != SS_OK ||
        ss_driver_bus_cancel(id, request.generation) != SS_OK ||
        ss_driver_bus_cancel(id, request.generation) != SS_STALE)
    {
        Worker_Fail(26u);
    }
    /* Start a real byte and leave it uncollected. A timer tick must revoke
     * the transaction without help from the issuing thread or the peer. */
    if (ss_driver_spi_start(id, 0u, &request, 8u) != SS_OK ||
        ss_driver_bus_poll_try(id, request.generation, &reply) != SS_WOULD_BLOCK ||
        request.generation == 0u || reply.length != UINT32_MAX)
    {
        Worker_Fail(27u);
    }
    *generation = request.generation;
}
#endif

void Worker_Run(void)
{
    uint32_t generation = 0u;
    for (uint32_t round = 1u; ; ++round)
    {
        Uart_StartRound(round);
#ifdef SS_DEVICE_SPI1
        Spi_StartRound(&generation);
#endif
        uint32_t peak = 0u;
        uint32_t counts = 0u;
#ifdef SS_CYCLE_BUDGET
        SsMeter meter;
        if (ss_kernel_thread_meter(&meter) != SS_OK || meter.counts_per_tick == 0u ||
            meter.app_budget_irqs != 0u || meter.app_peak_excess != 0u ||
            meter.thread_peak_excess != 0u)
        {
            Worker_Fail(31u);
        }
        peak = meter.app_peak_svc;
        counts = meter.counts_per_tick;
#endif
        Worker_Publish(round);
        Worker_Publish(generation);
        Worker_Publish(peak);
        Worker_Publish(counts);
        if (ss_kernel_job_complete() != SS_OK) { Worker_Fail(32u); }
    }
}
