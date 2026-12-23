/* Internal loopback only. A successful TX is checked separately from RX. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

static SsResult Echo_CheckFrame(uint32_t id, uint32_t fifo)
{
    const SsId device = SS_DEVICE_CAN1;
    SsCanFrame tx = { .id = id, .length = 3u, .data = { 1u, 2u, 3u } };
    uint32_t ticket = 0u;
    SsResult result = ss_driver_can_submit_try(device, &tx, 10u, &ticket);
    if (result != SS_OK) { return result; }
    for (unsigned int i = 0u; i < 15u; ++i)
    {
        SsCanTxStatus report;
        result = ss_driver_can_status(device, ticket, &report);
        if (result != SS_OK) { return result; }
        if (report.state == SS_CAN_SENT)
        {
            SsCanFrame rx;
            result = ss_driver_can_read_try(device, fifo, &rx);
            if (result != SS_OK) { return result; }
            if (rx.id != id || rx.length != tx.length || rx.flags != 0u) { return SS_IO; }
            for (uint32_t j = 0u; j < tx.length; ++j)
            {
                if (rx.data[j] != tx.data[j]) { return SS_IO; }
            }
            return SS_OK;
        }
        if (report.state != SS_CAN_PENDING && report.state != SS_CAN_RETRYING &&
            report.state != SS_CAN_CANCELLING) { return SS_IO; }
        result = ss_kernel_time_sleep(1u);
        if (result != SS_OK) { return result; }
    }
    result = ss_driver_can_cancel(device, ticket);
    return result == SS_OK ? SS_TIMEOUT : result;
}

void Echo_Run(void)
{
    for (;;)
    {
        SsResult result = Echo_CheckFrame(0x123u, 0u);
        if (result == SS_OK) { result = Echo_CheckFrame(SS_CAN_EXTENDED | 0x12345u, 1u); }
        if (result != SS_OK)
        {
            SsCanDiagnostics diagnostics;
            if (ss_driver_can_diagnostics(SS_DEVICE_CAN1, &diagnostics) != SS_OK) { return; }
            if (ss_driver_can_recover(SS_DEVICE_CAN1) != SS_OK) { return; }
        }
        if (ss_kernel_time_sleep(100u) != SS_OK) { return; }
    }
}
