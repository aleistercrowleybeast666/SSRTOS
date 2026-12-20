#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_test.h"

void Sender_Run(void)
{
    for (uint32_t round = 1u; round <= 64u; ++round)
    {
        SsDelivery report;
        SsResult status = ss_app_port_write(SS_PORT_REQUEST, round, &report);
        if (round == 1u)
        {
            if (status != SS_OK || report.delivered != UINT32_C(0xe0000000) || report.failed != 0u)
            {
                ss_arch_simulation_end(1u);
            }
        }
        else if (status != SS_PARTIAL || report.delivered != UINT32_C(0xc0000000) ||
                 report.failed != UINT32_C(0x20000000) || report.first_error != SS_FULL)
        {
            ss_arch_simulation_end(2u);
        }

        /* The higher priorities must run before this writer continues.
         * Do not sleep, wait or retry to give a late receiver a chance. */
        SsSample a;
        SsSample b;
        if (ss_app_port_read_try(SS_PORT_REPLYA, &a) != SS_OK || a.value != round ||
            ss_app_port_read_try(SS_PORT_REPLYB, &b) != SS_OK || b.value != round)
        {
            ss_arch_simulation_end(3u);
        }
    }
    /* Only the low-priority supervisor can run now. */
    (void)ss_kernel_time_sleep(10000u);
    ss_arch_simulation_end(6u);
}
