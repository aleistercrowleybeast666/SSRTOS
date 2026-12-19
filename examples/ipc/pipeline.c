/* Two-thread simulated acquisition. Never wait for a queue while
 * holding the statistics mutex. One event marks calibration, the
 * other marks the first complete sample. */
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_comm.h"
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

#define SAMPLE_COUNT 64u
#define CALIBRATED 1u
#define DATA_READY 2u
#define END_BATCH 4u
#define WAIT_TICKS 50u

static uint32_t produced;
static uint32_t expectedSum;

void Pipeline_Sample(void)
{
    if (ss_comm_semaphore_take(SS_IPC_GO, WAIT_TICKS) != SS_OK ||
        ss_comm_event_post(SS_IPC_READY, CALIBRATED) != SS_OK)
    {
        Sample_Finish(1u);
    }
    for (uint32_t i = 1u; i <= SAMPLE_COUNT; ++i)
    {
        if (ss_comm_mutex_lock(SS_IPC_COUNTERS, WAIT_TICKS) != SS_OK)
        {
            Sample_Finish(2u);
        }
        ++produced;
        expectedSum += i * i;
        if (ss_comm_mutex_unlock(SS_IPC_COUNTERS) != SS_OK ||
            ss_comm_queue_send(SS_IPC_MEASUREMENTS, i * i, WAIT_TICKS) != SS_OK)
        {
            Sample_Finish(3u);
        }
        if (i == 1u && ss_comm_event_post(SS_IPC_READY, DATA_READY) != SS_OK)
        {
            Sample_Finish(4u);
        }
    }
    /* The first static thread is the collector. */
    if (ss_comm_notify_send(0u, END_BATCH) != SS_OK)
    {
        Sample_Finish(5u);
    }
}

void Pipeline_Collect(void)
{
    if (ss_comm_semaphore_give(SS_IPC_GO) != SS_OK ||
        ss_comm_event_wait(SS_IPC_READY, CALIBRATED | DATA_READY,
                           SS_COMM_EVENT_ALL | SS_COMM_EVENT_CONSUME, WAIT_TICKS) != SS_OK)
    {
        Sample_Finish(6u);
    }
    uint32_t sum = 0u;
    for (uint32_t i = 1u; i <= SAMPLE_COUNT; ++i)
    {
        uint32_t measurement;
        if (ss_comm_queue_receive(SS_IPC_MEASUREMENTS, &measurement, WAIT_TICKS) != SS_OK ||
            measurement != i * i)
        {
            Sample_Finish(7u);
        }
        sum += measurement;
        if ((i % 8u) == 0u && ss_kernel_time_sleep(1u) != SS_OK)
        {
            Sample_Finish(8u);
        }
    }
    if (ss_comm_notify_wait(WAIT_TICKS) != SS_OK || ss_comm_notify_take_try() != END_BATCH ||
        ss_comm_mutex_lock(SS_IPC_COUNTERS, WAIT_TICKS) != SS_OK)
    {
        Sample_Finish(9u);
    }
    uint32_t valid = produced == SAMPLE_COUNT && sum == expectedSum && sum == 89440u;
    if (ss_comm_mutex_unlock(SS_IPC_COUNTERS) != SS_OK || !valid)
    {
        Sample_Finish(10u);
    }
    uint32_t extra;
    if (ss_comm_queue_receive(SS_IPC_MEASUREMENTS, &extra, 3u) != SS_TIMEOUT)
    {
        Sample_Finish(11u);
    }
    Sample_Finish(0u);
}
