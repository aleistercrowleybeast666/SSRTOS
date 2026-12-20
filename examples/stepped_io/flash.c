/* One requesting thread and one responder share two single-slot mailboxes.
 * Issue 0x9f only to a compatible SPI NOR device on the documented pins. */
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

#define JEDEC_READ_ID 0x9fu
#define FLASH_TIMEOUT_TICKS 20u

static SsResult Flash_ReadIdentifier(uint32_t *identifier)
{
    const SsId flash = SS_DEVICE_SPI1;
    SsBusRequest request = {
        .tx_length = 4u,
        .rx_length = 4u,
        .data = { JEDEC_READ_ID, 0xffu, 0xffu, 0xffu }
    };
    SsDriverPacket reply;
    SsResult status = ss_driver_spi_start(flash, 0u, &request, FLASH_TIMEOUT_TICKS);
    if (status != SS_OK) { return status; }
    for (;;)
    {
        status = ss_driver_bus_poll_try(flash, request.generation, &reply);
        if (status != SS_WOULD_BLOCK) { break; }
        status = ss_kernel_thread_yield();
        if (status != SS_OK)
        {
            const SsResult stopped = ss_driver_bus_cancel(flash, request.generation);
            return stopped == SS_OK ? status : stopped;
        }
    }
    if (status != SS_OK) { return status; }
    if (reply.length != 4u) { return SS_IO; }
    *identifier = ((uint32_t)reply.data[1] << 16) |
                  ((uint32_t)reply.data[2] << 8) |
                  (uint32_t)reply.data[3];
    return SS_OK;
}

void Flash_Run(void)
{
    for (;;)
    {
        uint32_t command;
        uint32_t value = 0u;
        if (ss_comm_queue_receive(SS_IPC_REQUEST, &command, SS_CORE_FOREVER) != SS_OK) { return; }
        const SsResult result = (command == (uint32_t)'S') ? Flash_ReadIdentifier(&value) : SS_INVALID;
        /* Successful replies use only the low 24 bits. Errors keep their i32 bit pattern. */
        const uint32_t reply = (result == SS_OK) ? value : (uint32_t)(int32_t)result;
        if (ss_comm_queue_send(SS_IPC_REPLY, reply, 0u) != SS_OK) { return; }
    }
}
