/* Isolated F4-C, Standard, one trusted test peer. Only PB10/PB11. */
#include "relay.h"

/* USART3 peer adapter */

static volatile RelayReport s_relay;

/* Only discard startup transients before the explicit preamble. Count
 * them separately. Every byte after synchronization must match exactly. */
static RelayResult Peer_Sync(void)
{
    const SsTick start = ss_kernel_time_now();
    uint32_t previous = 0u;
    for (uint32_t i = 0u; i < RELAY_WAIT_TICKS && ss_kernel_time_now() - start < RELAY_WAIT_TICKS; ++i)
    {
        uint32_t value = 0u;
        const SsResult result = Peer_Receive(&value);
        if (result == SS_OK && previous == RELAY_SYNC_1 && value == RELAY_SYNC_2) { return RELAY_OK; }
        if (result != SS_WOULD_BLOCK)
        {
            if (previous == RELAY_SYNC_1) { ++s_relay.auxiliary; }
            previous = result == SS_OK ? value : 0u;
            if (previous != RELAY_SYNC_1) { ++s_relay.auxiliary; }
        }
        if (ss_kernel_time_sleep(1u) != SS_OK) { return RELAY_JOB; }
    }
    return RELAY_WAIT;
}

static RelayResult Peer_Exchange(void)
{
    const RelayResult sync = Peer_Sync();
    if (sync != RELAY_OK) { return sync; }
    const SsTick start = ss_kernel_time_now();
    for (uint32_t round = 1u; round <= RELAY_ROUNDS; ++round)
    {
        uint32_t value = 0u;
        const SsTick mark = round == 1u ? start : s_relay.last;
        const SsTick limit = RELAY_GAP_TICKS;
        SsResult rx = SS_WOULD_BLOCK;
        for (uint32_t i = 0u; i < limit && ss_kernel_time_now() - mark < limit; ++i)
        {
            rx = Peer_Receive(&value);
            if (rx != SS_WOULD_BLOCK) { break; }
            if (ss_kernel_time_sleep(1u) != SS_OK) { return RELAY_JOB; }
        }
        if (rx == SS_WOULD_BLOCK) { return RELAY_WAIT; }
        if (rx != SS_OK) { return RELAY_UART_RX; }
        if (value != Relay_Encode(round)) { return RELAY_BYTE; }
        Relay_Accept(&s_relay, round);
        if (Peer_Send(Relay_Echo((uint8_t)value)) != SS_OK) { return RELAY_UART_TX; }
        ++s_relay.sent;
    }
    return RELAY_OK;
}

void Link_Run(void)
{
    s_relay.magic = RELAY_BEGIN;
    Peer_Init();
    Relay_Commit(&s_relay, Peer_Exchange());
    for (;;) { (void)ss_kernel_time_sleep(500u); }
}
