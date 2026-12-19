#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_probe.h"

#define IPC_LIMIT_TICKS 100u

static void Probe_Check(SsResult actual, SsResult expected, uint32_t step)
{
    if (actual != expected)
    {
        Probe_Finish(step, "IPC status");
    }
}

void Probe_High(void)
{
    uint32_t sample = 0;
    Probe_Check(ss_comm_semaphore_take(SS_IPC_GATE, IPC_LIMIT_TICKS), SS_OK, 1);
    Probe_Check(ss_comm_mutex_lock(SS_IPC_GUARD, IPC_LIMIT_TICKS), SS_OK, 2);
    Probe_Check(ss_comm_mutex_lock(SS_IPC_GUARD, 0), SS_OK, 3);
    Probe_Check(ss_comm_mutex_unlock(SS_IPC_GUARD), SS_OK, 4);
    Probe_Check(ss_comm_mutex_unlock(SS_IPC_GUARD), SS_OK, 5);
    Probe_Check(ss_comm_event_wait(SS_IPC_FLAGS, 3, SS_COMM_EVENT_ALL | SS_COMM_EVENT_CONSUME,
                                   IPC_LIMIT_TICKS), SS_OK, 6);
    Probe_Check(ss_comm_event_wait(SS_IPC_FLAGS, 1, 0, 0), SS_WOULD_BLOCK, 7);
    Probe_Check(ss_comm_queue_receive(SS_IPC_SAMPLES, NULL, 0), SS_DENIED, 8);
    Probe_Check(ss_comm_queue_receive(SS_IPC_SAMPLES, &sample, IPC_LIMIT_TICKS), SS_OK, 9);
    if (sample != 99u)
    {
        Probe_Finish(10, "direct handoff");
    }
    Probe_Check(ss_comm_queue_send(SS_IPC_SAMPLES, 1, 0), SS_OK, 11);
    Probe_Check(ss_comm_queue_send(SS_IPC_SAMPLES, 2, 0), SS_WOULD_BLOCK, 12);
    Probe_Check(ss_comm_queue_send(SS_IPC_SAMPLES, 3, IPC_LIMIT_TICKS), SS_OK, 13);
    Probe_Check(ss_comm_queue_receive(SS_IPC_SAMPLES, &sample, 0), SS_OK, 14);
    if (sample != 3u)
    {
        Probe_Finish(15, "blocked writer");
    }
    Probe_Check(ss_comm_queue_receive(SS_IPC_SAMPLES, &sample, 3), SS_TIMEOUT, 16);
    Probe_Check(ss_comm_semaphore_take(SS_IPC_GUARD, 0), SS_INVALID, 17);
    Probe_Finish(0, "semaphore mutex event queue blocking timeout");
}

void Probe_Low(void)
{
    uint32_t sample = 0;
    Probe_Check(ss_comm_mutex_lock(SS_IPC_GUARD, 0), SS_OK, 21);
    Probe_Check(ss_comm_semaphore_give(SS_IPC_GATE), SS_OK, 22);
    Probe_Check(ss_comm_mutex_unlock(SS_IPC_GUARD), SS_OK, 23);
    Probe_Check(ss_comm_event_post(SS_IPC_FLAGS, 1), SS_OK, 24);
    Probe_Check(ss_comm_event_post(SS_IPC_FLAGS, 2), SS_OK, 25);
    Probe_Check(ss_comm_queue_send(SS_IPC_SAMPLES, 99, 0), SS_OK, 26);
    Probe_Check(ss_comm_queue_receive(SS_IPC_SAMPLES, &sample, 0), SS_OK, 27);
    if (sample != 1u)
    {
        Probe_Finish(28, "wrong queue order");
    }
}
