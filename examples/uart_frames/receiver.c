#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

/* Read these application counters with a debugger. No console or TX pin. */
typedef struct
{
    uint32_t completed;
    uint32_t length;
    uint32_t sum;
    uint32_t timeouts;
    SsResult fault;
} ReceiverStats;

static volatile ReceiverStats receiverStats;

static SsResult Receiver_ReadOnce(void)
{
    SsBusFrameRequest request = {.rx_length = 512u};
    SsResult status = ss_driver_bus_frame_start(SS_DEVICE_USART2, 0u, &request, 500u);
    if (status != SS_OK)
    {
        return status;
    }

    uint32_t length = 0u;
    uint32_t sum = 0u;
    for (;;)
    {
        SsBusFrameReply reply;
        status = ss_driver_bus_frame_read_try(SS_DEVICE_USART2, request.generation, &reply);
        if (status == SS_WOULD_BLOCK)
        {
            status = ss_kernel_time_sleep(1u);
            if (status == SS_OK)
            {
                continue;
            }
        }
        if (status != SS_OK)
        {
            break;
        }
        if (reply.offset != length || reply.length == 0u ||
            reply.length > sizeof(reply.data) || reply.total > request.rx_length ||
            length + reply.length > reply.total)
        {
            status = SS_IO;
            break;
        }
        for (uint32_t i = 0u; i < reply.length; ++i)
        {
            sum += reply.data[i];
        }
        length += reply.length;
        if (length == reply.total)
        {
            receiverStats.length = length;
            receiverStats.sum = sum;
            ++receiverStats.completed;
            return SS_OK;
        }
    }
    (void)ss_driver_bus_cancel(SS_DEVICE_USART2, request.generation);
    return status;
}

void Receiver_Run(void)
{
    for (;;)
    {
        SsResult status = Receiver_ReadOnce();
        if (status == SS_TIMEOUT)
        {
            ++receiverStats.timeouts;
        }
        else if (status != SS_OK)
        {
            receiverStats.fault = status;
            return;
        }
    }
}
