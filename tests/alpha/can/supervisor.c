#include "can_trial.h"

static volatile CanReport s_can_supervised;

static _Noreturn void Supervisor_Finish(uint32_t failure)
{
    s_can_supervised.failure = failure;
    s_can_supervised.ended = ss_kernel_time_now();
    s_can_supervised.commit = 0x43414e32u;
    for (;;) { (void)ss_kernel_time_sleep(500u); }
}

static uint32_t Supervisor_Read(uint32_t epoch, SsTick limit)
{
    const SsTick start = ss_kernel_time_now();
    SsSample sample;
    do
    {
        const SsResult r = ss_app_port_read_try(SS_PORT_RESULT, &sample);
        if (r == SS_OK && sample.generation == epoch) { return sample.value; }
        if (r != SS_EMPTY) { Supervisor_Finish(41u); }
        (void)ss_kernel_time_sleep(5u);
    } while (ss_kernel_time_now() - start < limit);
    Supervisor_Finish(42u);
}

static void Supervisor_Round(uint32_t epoch)
{
    SsAppStatus status;
    SsSample old;
    SsDelivery sent;
    if (ss_app_status(SS_PEER_LINK, &status) != SS_OK || status.generation != epoch ||
        status.phase != SS_APP_RUNNING || status.faults != 0u ||
        ss_app_port_read_try(SS_PORT_RESULT, &old) != SS_EMPTY ||
        ss_app_port_write(SS_PORT_CMD, epoch, &sent) != SS_OK ||
        sent.delivered != 1u || sent.failed != 0u)
    {
        Supervisor_Finish(43u);
    }
    s_can_supervised.generation = epoch;
    const uint32_t failure = Supervisor_Read(epoch, 150000u);
    if (failure != 0u) { Supervisor_Finish(failure); }
    const uint32_t rounds = Supervisor_Read(epoch, 200u);
    if (rounds != CAN_ROUNDS) { Supervisor_Finish(44u); }
    s_can_supervised.rounds += rounds;
    const uint32_t digest = Supervisor_Read(epoch, 200u);
    if (epoch == 1u) { s_can_supervised.digest_one = digest; }
    else { s_can_supervised.digest_two = digest; }
    s_can_supervised.offline += Supervisor_Read(epoch, 200u);
    const uint32_t pressure = Supervisor_Read(epoch, 200u);
    s_can_supervised.accepted += pressure & 0xffffu;
    s_can_supervised.pressure += pressure >> 16;
    s_can_supervised.blocked += Supervisor_Read(epoch, 200u);
    s_can_supervised.denied += Supervisor_Read(epoch, 200u);
    const uint32_t start = Supervisor_Read(epoch, 200u);
    if (epoch == 1u) { s_can_supervised.transfer = start; }
}

void Supervisor_Run(void)
{
    s_can_supervised.magic = 0x43414e54u;
    s_can_supervised.role = 1u;
    s_can_supervised.started = ss_kernel_time_now();
    Supervisor_Round(1u);
    /* The reply has been received and checked. There is no outstanding
     * request at this boundary. No forced reset of the external CAN bus. */
    if (ss_app_restart(SS_PEER_LINK) != SS_OK) { Supervisor_Finish(45u); }
    Supervisor_Round(2u);
    Supervisor_Finish(0u);
}
