#include "status.h"

void Publisher_Distribute(void)
{
    /* Delivery bit n belongs to connections[n]. The archive does not
     * drain its one slot during this burst. Never resend to all lanes. */
    SsDelivery report;
    if (ss_app_port_write(SS_PORT_SAMPLE, 12u, &report) != SS_OK ||
        report.delivered != 7u || report.failed != 0u)
    {
        Sample_Finish(1u);
    }
    if (ss_app_port_write(SS_PORT_SAMPLE, 30u, &report) != SS_PARTIAL ||
        report.delivered != 3u || report.failed != 4u || report.first_error != SS_FULL)
    {
        Sample_Finish(2u);
    }
    if (ss_app_port_write(SS_PORT_TOTAL, 2u, &report) != SS_OK ||
        ss_app_port_write(SS_PORT_TOTAL, 3u, &report) != SS_BUSY)
    {
        Sample_Finish(3u);
    }
    for (uint32_t i = 0u; i < 90u; ++i)
    {
        SsSample answer;
        SsResult result = ss_app_port_collect_try(SS_PORT_TOTAL, &answer);
        if (result == SS_OK)
        {
            Sample_Finish(answer.value == 42u && answer.sequence == 1u ? 0u : 4u);
        }
        if (result != SS_WOULD_BLOCK || ss_kernel_time_sleep(1u) != SS_OK)
        {
            Sample_Finish(5u);
        }
    }
    Sample_Finish(6u);
}
