#include "cache_trial.h"

static volatile uint32_t s_error;

static _Noreturn void Supervisor_Fail(uint32_t reason)
{
    s_error = reason;
    for (;;) { (void)ss_kernel_job_complete(); }
}

static void Supervisor_Check(SsAppPhase phase, uint32_t generation, uint32_t faults)
{
    SsAppStatus status;
    if (ss_app_status(SS_PEER_WORKER, &status) != SS_OK || status.phase != phase ||
        status.generation != generation || status.faults != faults) { Supervisor_Fail(11u); }
}

static void Supervisor_CheckPulse(uint32_t gen, uint32_t expected)
{
    SsSample reply;
    if (expected != 0u)
    {
        Supervisor_Check(SS_APP_RUNNING, gen, gen == 1u ? 0u : 1u);
        if (ss_app_port_read_try(SS_PORT_FEED, &reply) != SS_OK ||
            reply.generation != gen || reply.value != expected) { Supervisor_Fail(12u); }
    }
    if (ss_app_port_read_try(SS_PORT_FEED, &reply) != SS_EMPTY) { Supervisor_Fail(13u); }
}

static void Supervisor_CheckFault(TrialPacket *packet)
{
    SsFault saved;
    Supervisor_Check(SS_APP_STOPPED, 1u, 1u);
    Supervisor_CheckPulse(1u, 0u);
    if (ss_kernel_fault_read(0u, &saved) != SS_OK || saved.app != SS_PEER_WORKER ||
        saved.thread != 0u || saved.kind != 6u || saved.generation != 1u ||
        saved.tick < 240u || saved.tick >= 260u || !(saved.status & 0x10000u))
    {
        Supervisor_Fail(14u);
    }
    packet->identity = saved.kind | (saved.app << 8u) | (saved.thread << 16u) | (saved.generation << 24u);
    packet->fault_tick = saved.tick;
    packet->pc = saved.pc;
    packet->sp = saved.sp;
    packet->status = saved.status;
    packet->address = saved.address;
    packet->exception_return = saved.exception_return;
    if (ss_app_resume(SS_PEER_WORKER) != SS_STATE ||
        ss_app_start(SS_PEER_WORKER) != SS_OK) { Supervisor_Fail(15u); }
}

static void Supervisor_Exercise(uint32_t round, TrialPacket *packet)
{
    switch (round)
    {
    case 1u:
        Supervisor_CheckPulse(1u, Trial_Fresh | Trial_Busy);
        if (ss_app_pause(SS_PEER_WORKER) != SS_OK) { Supervisor_Fail(21u); }
        break;
    case 2u:
        Supervisor_Check(SS_APP_PAUSED, 1u, 0u);
        Supervisor_CheckPulse(1u, 0u);
        if (ss_app_resume(SS_PEER_WORKER) != SS_OK) { Supervisor_Fail(22u); }
        break;
    case 3u:
        Supervisor_CheckPulse(1u, Trial_Success | Trial_Busy);
        break;
    case 4u:
        Supervisor_CheckFault(packet);
        break;
    case 5u:
        Supervisor_CheckPulse(2u, Trial_Fresh | Trial_Busy);
        if (ss_app_restart(SS_PEER_WORKER) != SS_OK) { Supervisor_Fail(25u); }
        Supervisor_Check(SS_APP_RUNNING, 3u, 1u);
        break;
    case 6u:
        Supervisor_CheckPulse(3u, Trial_Fresh | Trial_Held);
        if (ss_app_stop(SS_PEER_WORKER) != SS_OK) { Supervisor_Fail(26u); }
        break;
    case 7u:
        Supervisor_Check(SS_APP_STOPPED, 3u, 1u);
        Supervisor_CheckPulse(3u, 0u);
        if (ss_app_start(SS_PEER_WORKER) != SS_OK) { Supervisor_Fail(27u); }
        Supervisor_Check(SS_APP_RUNNING, 4u, 1u);
        break;
    default:
        Supervisor_Fail(28u);
    }
    packet->checks |= 1u << (round - 1u);
}

static void Supervisor_Witness(uint32_t round, TrialPacket *packet)
{
    SsDelivery report;
    if (round > 7u)
    {
        const uint32_t expired = round & 1u;
        const uint32_t result = round == 8u ? Trial_Fresh : (expired ? Trial_Timeout : Trial_Success);
        Supervisor_CheckPulse(4u, result | Trial_Busy);
        if (result == Trial_Timeout) { ++packet->timeouts; }
        if (result == Trial_Success) { ++packet->success; }
        packet->checks |= 1u << 7u;
    }
    packet->round = round;
    packet->tick = ss_kernel_time_now();
    packet->first_commit = round;
    packet->last_commit = round;
    if (ss_app_port_write_bytes(SS_PORT_PROOF_OUT, packet, sizeof(*packet), &report) != SS_OK ||
        report.delivered != (1u << 1u) /* second connection */ || report.failed != 0u) { Supervisor_Fail(31u); }
}

void Supervisor_Run(void)
{
    TrialPacket packet = { .magic = Trial_Magic };
    for (uint32_t round = 1u; ; ++round)
    {
        uint8_t byte = 0u;
        if (Trial_Round() != round || ss_driver_uart_completion_try(0u) != SS_DENIED ||
            ss_driver_uart_transmit_async(0u, &byte, 1u, 10u) != SS_DENIED)
        {
            Supervisor_Fail(32u);
        }
        if (round <= 7u) { Supervisor_Exercise(round, &packet); }
        if (round >= 7u) { Supervisor_Witness(round, &packet); }
        if (ss_kernel_job_complete() != SS_OK) { Supervisor_Fail(33u); }
    }
}
