#include "ss_app.h"
#include "ss_comm.h"
#include "ss_config.h"

static uint32_t s_sequence = 41u;
static uint32_t s_pending;

void Recorder_Run(void)
{
    SsDelivery delivery;
    if (s_sequence != 41u || s_pending != 0u ||
        ss_comm_mutex_lock(SS_IPC_COMMIT, 0u) != SS_OK)
    {
        return;
    }
    s_pending = ++s_sequence;
    if (ss_comm_queue_send(SS_IPC_ITEMS, s_pending, 0u) != SS_OK ||
        ss_app_port_write(SS_PORT_LATEST, s_pending, &delivery) != SS_OK)
    {
        (void)ss_comm_mutex_unlock(SS_IPC_COMMIT);
        return;
    }
    /* UsageFault while holding a private mutex, queue and State value. */
    __asm__ volatile("udf #0");
}
