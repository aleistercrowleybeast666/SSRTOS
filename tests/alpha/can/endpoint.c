/* Dedicated, isolated two-node bus only. No other identifier is transmitted. */
#include "can_trial.h"
#include "link_role.h"

static volatile CanReport s_can_report;

#if ALPHA_ROLE == 1
#define TX_ID 0x123u
#define RX_ID 0x124u

static void Can_Post(uint32_t value)
{
    SsDelivery result;
    if (ss_app_port_write(SS_PORT_DONE, value, &result) != SS_OK ||
        result.delivered != (1u << 1u) || result.failed != 0u)
    {
        s_can_report.failure = 90u;
        for (;;) { (void)ss_kernel_time_sleep(500u); }
    }
}
#else
#define TX_ID 0x124u
#define RX_ID 0x123u
#endif

static _Noreturn void Can_Finish(uint32_t failure)
{
    s_can_report.failure = failure;
    s_can_report.ended = ss_kernel_time_now();
    s_can_report.commit = 0x43414e32u;
#if ALPHA_ROLE == 1
    Can_Post(failure);
    Can_Post(s_can_report.rounds);
    Can_Post(s_can_report.digest_one);
    Can_Post(s_can_report.offline);
    Can_Post(s_can_report.accepted | (s_can_report.pressure << 16));
    Can_Post(s_can_report.blocked);
    Can_Post(s_can_report.denied);
    Can_Post(s_can_report.transfer);
#endif
    for (;;) { (void)ss_kernel_time_sleep(500u); }
}

static void Can_Send(uint32_t value)
{
    const SsTick start = ss_kernel_time_now();
    do
    {
        const SsResult r = ss_driver_can_send(LINK_DEVICE, TX_ID, value);
        if (r == SS_OK) { return; }
        if (r != SS_WOULD_BLOCK) { Can_Finish(11u); }
        ++s_can_report.blocked;
    } while (ss_kernel_time_now() - start < 25u);
    Can_Finish(12u);
}

typedef enum { CAN_GOT, CAN_TIMEOUT } CanWaitResult;

static CanWaitResult Can_Wait(uint32_t *word, SsTick timeout)
{
    const SsTick start = ss_kernel_time_now();
    do
    {
        const SsResult r = ss_driver_can_receive_try(LINK_DEVICE, RX_ID, word);
        if (r == SS_OK) { return CAN_GOT; }
        if (r != SS_WOULD_BLOCK) { Can_Finish(13u); }
        (void)ss_kernel_time_sleep(1u);
    } while (ss_kernel_time_now() - start < timeout);
    return CAN_TIMEOUT;
}

static void Can_Expect(uint32_t value, SsTick timeout)
{
    uint32_t word = 0u;
    if (Can_Wait(&word, timeout) != CAN_GOT) { Can_Finish(14u); }
    if (word != value) { Can_Finish(15u); }
}

#if ALPHA_ROLE == 1
static uint32_t Can_WaitEpoch(void)
{
    SsSample sample;
    const SsTick start = ss_kernel_time_now();
    do
    {
        const SsResult r = ss_app_port_read_try(SS_PORT_EPOCH, &sample);
        if (r == SS_OK && (sample.value == 1u || sample.value == 2u)) { return sample.value; }
        if (r != SS_EMPTY) { Can_Finish(21u); }
        (void)ss_kernel_time_sleep(1u);
    } while (ss_kernel_time_now() - start < 2000u);
    Can_Finish(22u);
}

static void Can_ProbePeer(void)
{
    uint32_t word = 0u;
    do
    {
        Can_Send(CAN_PROBE);
        if (Can_Wait(&word, 100u) == CAN_GOT)
        {
            if (word != CAN_READY) { Can_Finish(23u); }
            return;
        }
        ++s_can_report.offline;
    } while (s_can_report.offline < 1200u);
    Can_Finish(24u);
}

static void Can_Overload(void)
{
    Can_Send(CAN_LOAD);
    Can_Expect(CAN_ACK, 100u);
    for (uint32_t i = 0; i < CAN_PRESSURE; ++i)
    {
        Can_Send(CAN_BURST + i);
        ++s_can_report.pressure;
    }
    uint32_t word = 0u;
    if (Can_Wait(&word, 500u) != CAN_GOT || word <= CAN_DRAIN ||
        word > CAN_DRAIN + 3u) { Can_Finish(25u); }
    s_can_report.accepted = word - CAN_DRAIN;
}
#else
static void Can_Overload(void)
{
    Can_Expect(CAN_PROBE, 120000u);
    Can_Send(CAN_READY);
    Can_Expect(CAN_LOAD, 100u);
    Can_Send(CAN_ACK);
    (void)ss_kernel_time_sleep(150u);
    uint32_t word = 0u;
    while (Can_Wait(&word, 20u) == CAN_GOT)
    {
        if (word < CAN_BURST || word >= CAN_BURST + CAN_PRESSURE ||
            ++s_can_report.accepted > 3u) { Can_Finish(31u); }
    }
    if (s_can_report.accepted == 0u) { Can_Finish(32u); }
    Can_Send(CAN_DRAIN + s_can_report.accepted);
}
#endif

static uint32_t Can_Exchange(uint32_t epoch)
{
    uint32_t digest = 2166136261u;
    for (uint32_t i = 1u; i <= CAN_ROUNDS; ++i)
    {
        const uint32_t request = ((epoch-1u)*CAN_ROUNDS+i) * 0x9e3779b9u;
        const uint32_t response = request ^ 0x1b74c52eu;
#if ALPHA_ROLE == 1
        Can_Send(request);
        Can_Expect(response, 100u);
#else
        Can_Expect(request, i == 1u ? 1500u : 100u);
        Can_Send(response);
#endif
        ++s_can_report.rounds;
        digest = (digest ^ response) * 16777619u;
    }
    return digest;
}

void Link_Run(void)
{
    s_can_report.magic = 0x43414e54u;
    s_can_report.role = ALPHA_ROLE;
    s_can_report.started = ss_kernel_time_now();
    uint32_t word;
    if (ss_driver_can_send(LINK_DEVICE, 0x125u, 0u) != SS_DENIED ||
        ss_driver_can_receive_try(LINK_DEVICE, 0x125u, &word) != SS_DENIED) { Can_Finish(10u); }
    s_can_report.denied = 2u;
#if ALPHA_ROLE == 1
    s_can_report.generation = Can_WaitEpoch();
    if (s_can_report.generation == 1u)
    {
        Can_ProbePeer();
        Can_Overload();
    }
    s_can_report.transfer = ss_kernel_time_now();
    s_can_report.digest_one = Can_Exchange(s_can_report.generation);
#else
    s_can_report.generation = 1u;
    Can_Overload();
    s_can_report.transfer = ss_kernel_time_now();
    s_can_report.digest_one = Can_Exchange(1u);
    s_can_report.digest_two = Can_Exchange(2u);
#endif
    Can_Finish(0u);
}
