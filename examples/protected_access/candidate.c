#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

/* IDs are deliberately reused in the three application-local namespaces.
 * The only output here is local port 0. The publisher is application 0. */
enum { PUBLISHER_ID = 0, FOREIGN_STATE_PORT = 1 };

void Candidate_Run(void)
{
    for (uint32_t round = 1u; round <= 5u; ++round)
    {
        SsDelivery report;
        SsAppStatus status = { .generation = UINT32_MAX };
        SsSample sample = { .value = UINT32_MAX, .generation = UINT32_MAX };
        if (ss_app_port_read_try(SS_PORT_AUDIT, &sample) != SS_DENIED ||
            ss_app_port_read_try(FOREIGN_STATE_PORT, &sample) != SS_DENIED ||
            ss_app_port_wait(FOREIGN_STATE_PORT, 1u) != SS_DENIED ||
            ss_app_port_reply(FOREIGN_STATE_PORT, round, 0u) != SS_DENIED ||
            ss_app_port_collect_try(SS_PORT_AUDIT, &sample) != SS_DENIED ||
            sample.value != UINT32_MAX || sample.generation != UINT32_MAX ||
            ss_app_port_write(FOREIGN_STATE_PORT, 0u, &report) != SS_DENIED ||
            report.delivered != 0u || report.failed != 0u ||
            ss_app_status(PUBLISHER_ID, &status) != SS_DENIED ||
            status.generation != UINT32_MAX ||
            ss_app_stop(PUBLISHER_ID) != SS_DENIED ||
            ss_app_restart(PUBLISHER_ID) != SS_DENIED)
        {
            return;
        }
        if (round == 5u)
        {
            /* Only this path may generate the expected UsageFault. */
            __asm__ volatile("udf #0");
            return;
        }
        if (ss_app_port_write(SS_PORT_AUDIT, 9u * round, &report) != SS_OK ||
            report.delivered != 4u || report.failed != 0u ||
            ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
