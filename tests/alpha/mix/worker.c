/* Test-only stress application. No device grant, DMA, locks shared with another app or I/O. */
#include "ss_config.h"
#include "ss_app.h"
#include "ss_comm.h"
#include "ss_kernel.h"
#include "mix.h"

static volatile uint32_t s_data = 41u;
static volatile uint32_t s_fresh;
static volatile uint32_t s_spin;

static void Worker_Send(uint32_t value)
{
    SsDelivery sent;
    if (ss_app_port_write(SS_PORT_PULSE, value, &sent) != SS_OK ||
        sent.delivered != 1u || sent.failed != 0u) { Mix_Fail(11u); }
}

static void Worker_Fill(uint32_t round, uint32_t local)
{
    Worker_Send(round);
    Worker_Send(local);
    Worker_Send(Mix_StackFree());
    SsDelivery full;
    if (ss_app_port_write(SS_PORT_PULSE, UINT32_MAX, &full) != SS_FULL ||
        full.delivered != 0u || full.failed != 1u || full.first_error != SS_FULL)
    {
        Mix_Fail(12u);
    }
}

static void Worker_Burn(uint32_t start, uint32_t ticks)
{
    for (uint32_t i = 0u; i < 100000u; ++i)
    {
        for (uint32_t j = 0u; j < 32u; ++j) { s_spin += i + j; }
        if (ss_kernel_time_now() - start >= ticks) { return; }
    }
    Mix_Fail(13u);
}

void Worker_Run(void)
{
    for (uint32_t local = 1u; ; ++local)
    {
        const SsTick begin = ss_kernel_time_now();
        const uint32_t round = begin / 40u + 1u;
        SsBlockHandle lease, extra;
        if (begin % 40u > 1u || ++s_fresh != local || ++s_data != 41u + local ||
            ss_comm_mutex_lock(SS_IPC_GATE, 0u) != SS_OK ||
            ss_comm_pool_acquire_try(SS_IPC_SCRATCH, &lease) != SS_OK ||
            ss_comm_pool_acquire_try(SS_IPC_SCRATCH, &extra) != SS_EXHAUSTED)
        {
            Mix_Fail(14u);
        }
        Worker_Fill(round, local);
        switch (round & 7u)
        {
        case 1u: break;
        case 3u: Worker_Burn(begin, 4u); break;
        case 5u: case 7u: Worker_Burn(begin, 11u); break;
        case 2u: case 6u:
            /* Fault while holding the pool lease, lock and three queued records. */
            __asm__ volatile("udf #0");
            Mix_Fail(15u);
        default:
            /* The compare interrupt must stop this bounded overload before it returns. */
            Worker_Burn(begin, 18u);
            Mix_Fail(16u);
        }
        if (ss_comm_pool_release(SS_IPC_SCRATCH, &lease) != SS_OK ||
            ss_comm_pool_release(SS_IPC_SCRATCH, &lease) != SS_STALE ||
            ss_comm_mutex_unlock(SS_IPC_GATE) != SS_OK ||
            ss_kernel_job_complete() != SS_OK)
        {
            Mix_Fail(17u);
        }
    }
}
