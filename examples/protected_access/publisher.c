#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"

/* The publisher has no supervisory rights over the failed application. */
void Publisher_Run(void)
{
    uint32_t round = 0u;
    for (;;)
    {
        ++round;
        SsDelivery report;
        if (round > 5u)
        {
            SsFault other = { .kind = UINT32_MAX, .pc = UINT32_MAX };
            if (ss_kernel_fault_read(0u, &other) != SS_DENIED ||
                other.kind != UINT32_MAX || other.pc != UINT32_MAX)
            {
                return;
            }
        }
        if (ss_app_port_write(SS_PORT_STREAM, round, &report) != SS_OK ||
            report.delivered != 1u || report.failed != 0u ||
            ss_app_port_write(SS_PORT_LATEST, ~round, &report) != SS_OK ||
            report.delivered != 2u || report.failed != 0u ||
            ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
