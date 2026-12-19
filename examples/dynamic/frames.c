/* Each request owns one scratch area, one queue and one worker slot.
 * All storage, entry points and maxima are selected at build time. */
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_dynamic.h"
#include "ss_test.h"

static _Noreturn void Sample_Finish(uint32_t status)
{
#if SS_SIMULATION
    ss_arch_simulation_end(status);
#else
    /* Retain the first error in ordinary builds for SWD inspection. */
    static volatile uint32_t firstError;
    if (firstError == 0u)
    {
        firstError = status;
    }
    for (;;)
    {
        (void)ss_kernel_time_sleep(firstError == 0u ? 1000u : 250u);
    }
#endif
}

#define WORDS_PER_FRAME 8u

void Frames_Worker(void)
{
    SsTicket job;
    SsAllocation scratch;
    SsAllocation excess;
    if (ss_comm_queue_receive(SS_IPC_ASSIGNMENT, &job, 0u) != SS_OK ||
        ss_app_heap_allocate(WORDS_PER_FRAME * sizeof(uint32_t), &scratch) != SS_OK ||
        ss_app_heap_allocate(1u, &excess) != SS_EXHAUSTED)
    {
        Sample_Finish(1u);
    }
    uint32_t *words = (uint32_t *)(uintptr_t)scratch.address;
    uint32_t total = 0u;
    for (uint32_t i = 0u; i < WORDS_PER_FRAME; ++i)
    {
        uint32_t word;
        if (words[i] != 0u || ss_comm_object_apply_try(job, SS_COMM_RECEIVE, 0u, &word) != SS_OK)
        {
            Sample_Finish(2u);
        }
        words[i] = word * (i + 1u);
        total += words[i];
    }
    if (ss_app_heap_free(scratch.ticket) != SS_OK || ss_app_heap_free(scratch.ticket) != SS_STALE ||
        ss_comm_queue_send(SS_IPC_OUTPUT, total, 0u) != SS_OK ||
        ss_comm_notify_send(0u, 1u) != SS_OK)
    {
        Sample_Finish(3u);
    }
    /* Returning from the entry point also reclaims the worker slot. */
}

void Frames_Run(void)
{
    for (uint32_t frame = 1u; frame <= 32u; ++frame)
    {
        SsTicket job;
        SsTicket worker;
        SsTicket excess;
        uint32_t ignored;
        if (ss_comm_object_create(SS_OBJECT_QUEUE, WORDS_PER_FRAME, &job) != SS_OK ||
            ss_comm_object_create(SS_OBJECT_TIMER, 0u, &excess) != SS_EXHAUSTED)
        {
            Sample_Finish(4u);
        }
        for (uint32_t i = 0u; i < WORDS_PER_FRAME; ++i)
        {
            if (ss_comm_object_apply_try(job, SS_COMM_SEND, frame + i, &ignored) != SS_OK)
            {
                Sample_Finish(5u);
            }
        }
        uint32_t sum;
        if (ss_comm_queue_send(SS_IPC_ASSIGNMENT, job, 0u) != SS_OK ||
            ss_kernel_thread_create(0u, 2u, &worker) != SS_OK ||
            ss_comm_notify_wait(50u) != SS_OK || ss_comm_notify_take_try() != 1u ||
            ss_comm_queue_receive(SS_IPC_OUTPUT, &sum, 0u) != SS_OK ||
            sum != frame * 36u + 168u)
        {
            Sample_Finish(6u);
        }
        /* The higher priority worker has already returned. Its ticket
         * must not target the next occupant of this thread slot. */
        if (ss_kernel_thread_destroy(worker) != SS_STALE ||
            ss_comm_object_destroy(job) != SS_OK ||
            ss_comm_object_apply_try(job, SS_COMM_SEND, 0u, &ignored) != SS_STALE)
        {
            Sample_Finish(7u);
        }
    }
    Sample_Finish(0u);
}
