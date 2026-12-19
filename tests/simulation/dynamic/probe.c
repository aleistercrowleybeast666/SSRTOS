#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_dynamic.h"
#include "ss_probe.h"

static void Probe_Check(SsResult actual, SsResult expected, uint32_t step)
{
    if (actual != expected)
    {
        Probe_Finish(step, "dynamic status");
    }
}

void Probe_Worker(void)
{
    Probe_Check(ss_comm_notify_send(0, 0x20u), SS_OK, 30);
    Probe_Check(ss_kernel_time_sleep(1000), SS_OK, 31);
}

void Probe_Main(void)
{
    SsAllocation buffer, next;
    SsTicket object, other;
    uint32_t value;
    Probe_Check(ss_app_heap_allocate(60, &buffer), SS_OK, 1);
    *(uint32_t *)(uintptr_t)buffer.address = 0x12345678u;
    Probe_Check(ss_app_heap_allocate(8, &next), SS_EXHAUSTED, 2);
    Probe_Check(ss_app_heap_free(buffer.ticket), SS_OK, 3);
    Probe_Check(ss_app_heap_free(buffer.ticket), SS_STALE, 4);
    Probe_Check(ss_app_heap_allocate(60, &next), SS_OK, 5);
    if (*(uint32_t *)(uintptr_t)next.address != 0 || next.ticket == buffer.ticket)
    {
        Probe_Finish(6, "data or handle survived recycle");
    }
    Probe_Check(ss_app_heap_free(next.ticket), SS_OK, 7);
    Probe_Check(ss_comm_object_create(SS_OBJECT_QUEUE, SS_COMM_DYNAMIC_QUEUE_CAPACITY, &object), SS_OK, 8);
    Probe_Check(ss_comm_object_create(SS_OBJECT_TIMER, 0, &other), SS_EXHAUSTED, 9);
    Probe_Check(ss_comm_object_apply_try(object, SS_COMM_SEND, 42, &value), SS_OK, 10);
    Probe_Check(ss_comm_object_apply_try(object, SS_COMM_RECEIVE, 0, &value), SS_OK, 11);
    if (value != 42)
    {
        Probe_Finish(12, "queue data");
    }
    Probe_Check(ss_comm_object_destroy(object), SS_OK, 13);
    Probe_Check(ss_comm_object_create(SS_OBJECT_TIMER, 0, &other), SS_OK, 14);
    Probe_Check(ss_comm_object_apply_try(other, SS_COMM_TIMER_ARM, 2, &value), SS_OK, 15);
    Probe_Check(ss_kernel_time_sleep(4), SS_OK, 16);
    Probe_Check(ss_comm_object_apply_try(other, SS_COMM_TIMER_POLL, 0, &value), SS_OK, 17);
    if (value != 1)
    {
        Probe_Finish(18, "timer expiry");
    }
    Probe_Check(ss_comm_object_destroy(other), SS_OK, 19);
    for (unsigned i = 0; i < 32; ++i)
    {
        Probe_Check(ss_kernel_thread_create(0, 1, &object), SS_OK, 20);
        if (ss_comm_notify_take_try() != 0x20u)
        {
            Probe_Finish(21, "no dynamic worker");
        }
        Probe_Check(ss_kernel_thread_create(0, 1, &other), SS_EXHAUSTED, 22);
        Probe_Check(ss_kernel_thread_destroy(object), SS_OK, 23);
        Probe_Check(ss_kernel_thread_destroy(object), SS_STALE, 24);
    }
    Probe_Finish(0, "private heap dynamic IPC timers worker recycle");
}
