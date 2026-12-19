/* A simulated encoder posts rising/falling edges to a higher priority
 * state machine. This sample does not require any board pin. */
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_test.h"

#define ENCODER_RISE UINT32_C(1)
#define ENCODER_FALL UINT32_C(2)

static _Noreturn void Encoder_Finish(uint32_t status)
{
#if SS_SIMULATION
    ss_arch_simulation_end(status);
#else
    /* Available to the debugger in a normal build. */
    static volatile uint32_t lastStatus;
    lastStatus = status;
    for (;;)
    {
        (void)ss_kernel_time_sleep(lastStatus == 0u ? 1000u : 250u);
    }
#endif
}

void Encoder_CountEdges(void)
{
    uint32_t pulses = 0u;
    uint32_t expected = ENCODER_RISE;
    while (pulses < 64u)
    {
        if (ss_comm_notify_wait(30u) != SS_OK)
        {
            Encoder_Finish(1u);
        }
        uint32_t observed = ss_comm_notify_take_try();
        if (observed != expected)
        {
            Encoder_Finish(2u);
        }
        if (observed == ENCODER_FALL)
        {
            ++pulses;
        }
        expected = expected == ENCODER_RISE ? ENCODER_FALL : ENCODER_RISE;
    }
    Encoder_Finish(0u);
}

void Encoder_GenerateEdges(void)
{
    for (uint32_t i = 0u; i < 128u; ++i)
    {
        const uint32_t edge = (i & 1u) == 0u ? ENCODER_RISE : ENCODER_FALL;
        if (ss_comm_notify_send(0u, edge) != SS_OK || ss_kernel_time_sleep(2u) != SS_OK)
        {
            Encoder_Finish(3u);
        }
    }
    for (;;)
    {
        (void)ss_kernel_time_sleep(1000u);
    }
}
