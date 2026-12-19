#include "ss_app.h"
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_test.h"

static uint32_t sequence = 41u;
static uint32_t pending;

void Recorder_Run(void)
{
    for (;;)
    {
        SsDelivery report;
        /* The private mutex and queue belong to this whole application.
         * A restart must restore both and reinitialize data and bss. */
        if (ss_comm_mutex_lock(SS_IPC_COMMIT, 0u) != SS_OK)
        {
            return;
        }
#if SS_SIMULATION
        if (sequence != 41u || pending != 0u)
        {
            ss_arch_simulation_end(1u);
        }
#endif
        pending = ++sequence;
        if (ss_comm_queue_send(SS_IPC_ITEMS, pending, 0u) != SS_OK ||
            ss_app_port_write(SS_PORT_LATEST, pending, &report) != SS_OK)
        {
            (void)ss_comm_mutex_unlock(SS_IPC_COMMIT);
            return;
        }
#if SS_SIMULATION
        /* Exit by a UsageFault with an owned lock and an unconsumed
         * queue item. Three consecutive faults must stop this partition. */
        __asm__ volatile("udf #0");
        ss_arch_simulation_end(2u);
#else
        uint32_t stored;
        SsResult received = ss_comm_queue_receive(SS_IPC_ITEMS, &stored, 0u);
        if (ss_comm_mutex_unlock(SS_IPC_COMMIT) != SS_OK ||
            received != SS_OK || stored != pending ||
            ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
#endif
    }
}
