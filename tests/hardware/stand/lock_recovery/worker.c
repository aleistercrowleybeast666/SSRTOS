#include "ss_app.h"
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_test.h"
#include "stand_plan.h"

#include <stdatomic.h>

/* All state belongs to this application. The fault leaves a sticky event,
 * a live mutex, a blocked waiter, a ready rival and two queued messages. */
enum
{
    STAGE_IDLE,
    STAGE_HELD,
    STAGE_WAITING,
    STAGE_SLEEPING,
    STAGE_HANDOFF,
    STAGE_ACQUIRED
};

static _Atomic uint32_t s_stage;
static _Atomic uint32_t s_frame;
static _Atomic uint32_t s_middle;
static _Atomic uint32_t s_wait;
static volatile uint32_t s_data = 41u;
static volatile uint32_t s_bss;

static _Noreturn void Worker_Fail(uint32_t code)
{
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    SsDelivery sent;
    (void)ss_app_port_write(SS_PORT_PROOF, LOCK_ERROR_FLAG | code, &sent);
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

static void Worker_WaitGate(void)
{
    if (s_stage != STAGE_IDLE ||
        ss_comm_event_wait(SS_IPC_GATE, 1u, SS_COMM_EVENT_ANY, 32u) != SS_OK ||
        s_stage != STAGE_HELD)
    {
        Worker_Fail(11u);
    }
}

static void Worker_WaitTimeout(void)
{
    const uint32_t begin = ss_kernel_time_now();
    if (ss_comm_mutex_lock(SS_IPC_GUARD, LOCK_TIMEOUT_TICKS) != SS_TIMEOUT)
    {
        Worker_Fail(12u);
    }
    const uint32_t elapsed = ss_kernel_time_now() - begin;
    if (elapsed < LOCK_TIMEOUT_TICKS || elapsed > LOCK_TIMEOUT_LIMIT ||
        s_stage != STAGE_SLEEPING)
    {
        Worker_Fail(13u);
    }
    /* Only the owner can end its sleeping phase. The timeout can occur
     * on either side of Middle's first instruction after the event.
     * Nonzero wait is an independent, single-attempt retry receipt. */
    s_wait = elapsed;
}

void Worker_High(void)
{
    for (;;)
    {
        Worker_WaitGate();
        if (ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_WOULD_BLOCK ||
            ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_DENIED)
        {
            Worker_Fail(14u);
        }
        s_stage = STAGE_WAITING;
        if (s_frame == LOCK_TIMEOUT_FRAME) { Worker_WaitTimeout(); }
        if (ss_comm_mutex_lock(SS_IPC_GUARD, 20u) != SS_OK ||
            s_stage != STAGE_HANDOFF ||
            ss_comm_mutex_repair(SS_IPC_GUARD) != SS_STATE ||
            ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_DEADLOCK)
        {
            Worker_Fail(15u);
        }
        s_stage = STAGE_ACQUIRED;
        if (ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_OK ||
            ss_kernel_job_complete() != SS_OK)
        {
            Worker_Fail(16u);
        }
    }
}

void Worker_Middle(void)
{
    for (uint32_t local = 1u; ; ++local)
    {
        /* A single non-consuming event makes both contenders ready. The
         * owner must run before this thread once the high waiter blocks. */
        if (s_stage != STAGE_IDLE ||
            ss_comm_event_wait(SS_IPC_GATE, 1u, SS_COMM_EVENT_ANY, 32u) != SS_OK ||
            s_stage != (s_frame == LOCK_TIMEOUT_FRAME ? STAGE_SLEEPING : STAGE_ACQUIRED))
        {
            Worker_Fail(17u);
        }
        s_middle = local;
        if (ss_kernel_job_complete() != SS_OK) { Worker_Fail(18u); }
    }
}

static uint32_t Worker_Burst(uint32_t local)
{
    SsDelivery sent;
    for (uint32_t i = 0u; i < 2u; ++i)
    {
        if (ss_app_port_write(SS_PORT_BURST, 2u * local + i, &sent) != SS_OK ||
            sent.delivered != 1u || sent.failed != 0u || sent.first_error != SS_OK)
        {
            Worker_Fail(21u);
        }
    }
    uint32_t refused = 0u;
    for (uint32_t i = 0u; i < LOCK_BURST_REJECTS; ++i)
    {
        if (ss_app_port_write(SS_PORT_BURST, UINT32_MAX, &sent) != SS_FULL ||
            sent.delivered != 0u || sent.failed != 1u || sent.first_error != SS_FULL)
        {
            Worker_Fail(22u);
        }
        ++refused;
    }
    return refused;
}

static void Worker_Challenge(uint32_t local)
{
    if (++s_bss != local || ++s_data != 41u + local || s_middle != local - 1u ||
        ss_comm_event_wait(SS_IPC_GATE, 1u, SS_COMM_EVENT_ANY, 0u) != SS_WOULD_BLOCK ||
        ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_OK ||
        ss_comm_mutex_repair(SS_IPC_GUARD) != SS_STATE)
    {
        Worker_Fail(23u);
    }
    s_frame = ss_kernel_time_now() / LOCK_FRAME_TICKS + 1u;
    s_wait = 0u;
    s_stage = STAGE_HELD;
    if (ss_comm_event_post(SS_IPC_GATE, 1u) != SS_OK ||
        s_stage != STAGE_WAITING || s_middle != local - 1u ||
        ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_DEADLOCK)
    {
        Worker_Fail(24u);
    }
}

static void Worker_Inject(uint32_t local)
{
    (void)Worker_Burst(local);
    if (s_stage != STAGE_WAITING || s_middle != local - 1u ||
        ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_DEADLOCK)
    {
        Worker_Fail(25u);
    }
    __asm__ volatile(".global Lock_UdfSite\n"
                     "Lock_UdfSite:\n"
                     "udf #0\n" ::: "memory");
    Worker_Fail(26u);
}

static void Worker_Transfer(uint32_t local)
{
    if (ss_comm_event_clear(SS_IPC_GATE, 1u) != SS_OK) { Worker_Fail(27u); }
    if (s_frame == LOCK_TIMEOUT_FRAME)
    {
        s_stage = STAGE_SLEEPING;
        if (ss_kernel_time_sleep(11u) != SS_OK || s_stage != STAGE_SLEEPING ||
            s_middle != local || s_wait < LOCK_TIMEOUT_TICKS || s_wait > LOCK_TIMEOUT_LIMIT)
        {
            Worker_Fail(28u);
        }
    }
    s_stage = STAGE_HANDOFF;
    if (ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_OK ||
        s_stage != STAGE_ACQUIRED || s_middle != local ||
        ss_comm_mutex_lock(SS_IPC_GUARD, 0u) != SS_OK ||
        ss_comm_mutex_unlock(SS_IPC_GUARD) != SS_OK)
    {
        Worker_Fail(29u);
    }
    s_stage = STAGE_IDLE;
}

void Worker_Owner(void)
{
    for (uint32_t local = 1u; ; ++local)
    {
        Worker_Challenge(local);
        if (s_frame == LOCK_FAULT_FRAME) { Worker_Inject(local); }
        Worker_Transfer(local);
        const uint32_t refused = Worker_Burst(local);
        const uint32_t proof = (s_wait << 24u) | (refused << 20u) | (local & LOCK_LOCAL_MASK);
        SsDelivery sent;
        if (ss_app_port_write(SS_PORT_PROOF, proof, &sent) != SS_OK ||
            sent.delivered != 2u || sent.failed != 0u ||
            ss_kernel_job_complete() != SS_OK)
        {
            Worker_Fail(30u);
        }
    }
}
