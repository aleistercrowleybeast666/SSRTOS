#include "ss_app.h"
#include "ss_comm.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"
#include "stand_plan.h"

typedef struct
{
    uint32_t magic, version, failure, rounds, ticks, records, scenario, commit;
    SsFault fault;
    uint32_t pulse, denied, stopped, generation, local, handoffs, timeouts, wait_ticks;
    uint32_t received, rejected, burst_sequence, proof_sequence, end_commit;
} LockReport;

_Static_assert(sizeof(LockReport) == 31u * sizeof(uint32_t), "lock recovery layout");
static volatile LockReport s_bench_report;

static _Noreturn void Lock_Fail(uint32_t code)
{
    s_bench_report.failure = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

static void Lock_CheckStatus(SsAppPhase phase, uint32_t gen, uint32_t faults)
{
    SsAppStatus status;
    if (ss_app_status(SS_PEER_WORKER, &status) != SS_OK ||
        status.phase != phase || status.generation != gen || status.faults != faults)
    {
        Lock_Fail(41u);
    }
    s_bench_report.generation = gen;
}

static void Lock_CheckEmpty(SsId port)
{
    SsSample unused;
    if (ss_app_port_read_try(port, &unused) != SS_EMPTY) { Lock_Fail(42u); }
}

static void Lock_CheckPeer(uint32_t frame)
{
    /* Object zero is the worker's mutex. The peer has no IPC grant. */
    if (ss_comm_mutex_lock(0u, 0u) != SS_DENIED ||
        ss_comm_mutex_unlock(0u) != SS_DENIED)
    {
        Lock_Fail(43u);
    }
    ++s_bench_report.denied;
    SsSample pulse;
    if (ss_app_port_read_try(SS_PORT_HEARTBEAT, &pulse) != SS_OK ||
        pulse.value != frame || pulse.generation != 1u || pulse.sequence != frame ||
        pulse.tick_high != 0u || pulse.tick_low / LOCK_FRAME_TICKS != frame - 1u ||
        pulse.tick_low % LOCK_FRAME_TICKS < 40u || pulse.tick_low % LOCK_FRAME_TICKS >= 48u)
    {
        Lock_Fail(44u);
    }
    Lock_CheckEmpty(SS_PORT_HEARTBEAT);
    s_bench_report.pulse = pulse.value;
}

static void Lock_CheckStop(uint32_t frame)
{
    SsFault saved;
    Lock_CheckStatus(SS_APP_STOPPED, 1u, 1u);
    Lock_CheckEmpty(SS_PORT_INBOX);
    Lock_CheckEmpty(SS_PORT_RECEIPT);
    if (ss_kernel_fault_read(0u, &saved) != SS_OK || saved.kind != 6u ||
        saved.app != SS_PEER_WORKER || saved.thread != 2u || saved.generation != 1u ||
        saved.tick < LOCK_FRAME_TICKS || saved.tick >= LOCK_FRAME_TICKS + 40u ||
        saved.status != UINT32_C(0x10000) || saved.address != 0u ||
        saved.exception_return != UINT32_C(0xfffffffd))
    {
        Lock_Fail(45u);
    }
    s_bench_report.fault = saved;
    s_bench_report.records = 1u;
    ++s_bench_report.stopped;
    if (frame == LOCK_STOPPED_FRAME)
    {
        /* Hold stopped across a complete worker window before any restart. */
        if (ss_app_resume(SS_PEER_WORKER) != SS_STATE ||
            ss_app_start(SS_PEER_WORKER) != SS_OK)
        {
            Lock_Fail(46u);
        }
        Lock_CheckStatus(SS_APP_RUNNING, 2u, 1u);
        Lock_CheckEmpty(SS_PORT_INBOX);
        Lock_CheckEmpty(SS_PORT_RECEIPT);
    }
}

static void Lock_ReadBurst(uint32_t frame, uint32_t local, uint32_t generation)
{
    /* The two fault-frame sends advance sequence but are invalidated on
     * stop. Four failed sends per burst must not evict either FIFO entry. */
    const uint32_t pair = frame == 1u ? 1u : frame - 1u;
    for (uint32_t i = 0u; i < 2u; ++i)
    {
        SsSample msg;
        if (ss_app_port_read_try(SS_PORT_INBOX, &msg) != SS_OK ||
            msg.value != 2u * local + i || msg.generation != generation ||
            msg.sequence != 2u * pair - 1u + i || msg.tick_high != 0u ||
            msg.tick_low / LOCK_FRAME_TICKS != frame - 1u ||
            msg.tick_low % LOCK_FRAME_TICKS >= 40u)
        {
            Lock_Fail(47u);
        }
        ++s_bench_report.received;
        s_bench_report.burst_sequence = msg.sequence;
    }
    Lock_CheckEmpty(SS_PORT_INBOX);
}

static void Lock_CheckWait(uint32_t frame, uint32_t wait)
{
    if (frame == LOCK_TIMEOUT_FRAME)
    {
        if (wait < LOCK_TIMEOUT_TICKS || wait > LOCK_TIMEOUT_LIMIT) { Lock_Fail(50u); }
        ++s_bench_report.timeouts;
        s_bench_report.wait_ticks = wait;
    }
    else if (wait != 0u) { Lock_Fail(51u); }
}

static void Lock_CheckWorker(uint32_t frame)
{
    const uint32_t generation = frame == 1u ? 1u : 2u;
    const uint32_t local = frame == 1u ? 1u : frame - LOCK_STOPPED_FRAME;
    SsSample proof;
    Lock_CheckStatus(SS_APP_RUNNING, generation, generation - 1u);
    if (ss_app_port_read_try(SS_PORT_RECEIPT, &proof) != SS_OK) { Lock_Fail(48u); }
    if ((proof.value & LOCK_ERROR_FLAG) != 0u) { Lock_Fail(proof.value); }
    const uint32_t refused = (proof.value >> 20u) & 15u;
    const uint32_t wait = proof.value >> 24u;
    if ((proof.value & LOCK_LOCAL_MASK) != (local & LOCK_LOCAL_MASK) ||
        refused != LOCK_BURST_REJECTS || proof.sequence != s_bench_report.handoffs + 1u ||
        proof.generation != generation || proof.tick_high != 0u ||
        proof.tick_low / LOCK_FRAME_TICKS != frame - 1u ||
        proof.tick_low % LOCK_FRAME_TICKS >= 40u)
    {
        Lock_Fail(49u);
    }
    Lock_CheckWait(frame, wait);
    Lock_CheckEmpty(SS_PORT_RECEIPT);
    Lock_ReadBurst(frame, local, generation);
    s_bench_report.local = local;
    s_bench_report.proof_sequence = proof.sequence;
    s_bench_report.rejected += refused;
    ++s_bench_report.handoffs;
}

void Supervisor_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53534c43);
    s_bench_report.version = 1u;
    s_bench_report.scenario = 12u;
    for (uint32_t frame = 1u; ; ++frame)
    {
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        Lock_CheckPeer(frame);
        if (frame == LOCK_FAULT_FRAME || frame == LOCK_STOPPED_FRAME) { Lock_CheckStop(frame); }
        else { Lock_CheckWorker(frame); }
        SsFault extra;
        if (ss_kernel_fault_read(1u, &extra) != SS_EMPTY) { Lock_Fail(52u); }
        const uint32_t now = ss_kernel_time_now();
        if (now / LOCK_FRAME_TICKS != frame - 1u || now % LOCK_FRAME_TICKS < 48u)
        {
            Lock_Fail(53u);
        }
        s_bench_report.rounds = frame;
        s_bench_report.ticks = now;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.end_commit = frame;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = frame;
#if SS_SIMULATION
        if (frame == 8u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_job_complete() != SS_OK) { Lock_Fail(54u); }
    }
}
