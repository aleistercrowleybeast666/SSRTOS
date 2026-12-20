#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

static volatile uint32_t s_data = 41u;
static volatile uint32_t s_bss;

/* A stale private image, lost continuation, or accepted peer stop prevents
 * the next expected pulse. No peripheral, DMA or self-restart privilege. */
void Worker_Run(void)
{
    for (uint32_t local = 1u; ; ++local)
    {
        SsDelivery delivery;
        if (++s_bss != local || ++s_data != 41u + local ||
            ss_app_stop(1u) != SS_DENIED ||
            ss_app_port_write(SS_PORT_PULSE, local, &delivery) != SS_OK ||
            delivery.delivered != 1u || delivery.failed != 0u)
        {
            return;
        }
        /* The two suspended windows put local job four in frame six. The
         * already committed queue entry must be invalidated on fault stop. */
        if (local == 4u && ss_kernel_time_now() < 240u)
        {
            __asm__ volatile("udf #0");
        }
        if (ss_kernel_job_complete() != SS_OK) { return; }
    }
}
