/* Exercise a running internal compare and one queued loopback frame.
 * Diagnostic bits are reported before failing so a stale frame and stale
 * timer can be distinguished on the original, unmodified runtime. */
#include "controller.h"

_Static_assert(TEST_CAN == 0u && TEST_TIMER == 1u, "peer denial probes need the real device IDs");

static uint32_t Timer_Mismatch(SsTimerField field, uint32_t expected)
{
    uint32_t actual = UINT32_MAX;
    return ss_driver_timer_query(TEST_TIMER, field, &actual) != SS_OK || actual != expected;
}

static uint32_t Timer_Check(uint32_t active)
{
    uint32_t result = Timer_Mismatch(SS_TIMER_RUNNING, active);
    result |= Timer_Mismatch(SS_TIMER_PERIOD_US, active ? Test_Period : Test_Limit) << 1u;
    result |= Timer_Mismatch(SS_TIMER_PULSE_US, active ? Test_Pulse : 0u) << 2u;
    result |= Timer_Mismatch(SS_TIMER_COMPARED, active) << 3u;
    result |= Timer_Mismatch(SS_TIMER_UPDATED, active) << 4u;
    return result;
}

static uint32_t Can_Check(uint32_t expected)
{
    uint32_t data = 0u;
    const SsResult received = ss_driver_can_receive_try(TEST_CAN, Test_CanId, &data);
    uint32_t error = 0u;
    if (expected == 0u)
    {
        if (received == SS_OK) { error = 1u << 5u | ((data & 0xffu) << 16u); }
        else if (received != SS_WOULD_BLOCK) { error = 1u << 6u; }
    }
    else if (received != SS_OK || data != (Test_Payload | expected))
    {
        error = 1u << 7u;
    }
    if (ss_driver_can_receive_try(TEST_CAN, Test_CanId, &data) != SS_WOULD_BLOCK ||
        ss_driver_can_send(TEST_CAN, Test_CanId + 1u, 0u) != SS_DENIED ||
        ss_driver_can_receive_try(TEST_CAN, Test_CanId + 1u, &data) != SS_DENIED)
    {
        error |= 1u << 8u;
    }
    return error;
}

static uint32_t Worker_Step(uint32_t round)
{
    const uint32_t previous = round == 3u ? 1u : (round > 8u ? round - 1u : 0u);
    uint32_t error = Timer_Check(previous != 0u);
    error |= Can_Check(previous);
    if (error != 0u) { return error; }
    if (ss_driver_timer_reset(TEST_TIMER) != SS_OK || Timer_Check(0u) != 0u ||
        ss_driver_timer_configure(TEST_TIMER, Test_Period) != SS_OK ||
        ss_driver_pwm_write(TEST_TIMER, 1u, Test_Pulse) != SS_OK ||
        ss_driver_timer_run(TEST_TIMER, 1u) != SS_OK ||
        ss_driver_pwm_write(TEST_TIMER, 1u, 1u) != SS_BUSY)
    {
        return 1u << 9u;
    }
    if (ss_driver_can_send(TEST_CAN, Test_CanId, Test_Payload | round) != SS_OK) { return 1u << 10u; }
    return 0u;
}

void Worker_Run(void)
{
    for (;;)
    {
        SsDelivery delivery;
        const uint32_t round = Test_Round();
        /* Leave the frame submitted in round 3 unread, with timer running. */
        if (round == 4u && Timer_Check(1u) == 0u) { __asm__ volatile("udf #0" ::: "memory"); }
        const uint32_t result = Worker_Step(round);
        if (ss_app_port_write(SS_PORT_PULSE, result, &delivery) != SS_OK ||
            delivery.delivered != 1u || delivery.failed != 0u ||
            ss_kernel_job_complete() != SS_OK)
        {
            for (;;) { (void)ss_kernel_job_complete(); }
        }
    }
}
